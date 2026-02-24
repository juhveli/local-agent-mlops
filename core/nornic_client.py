import os
import json
import hashlib
from typing import List, Dict, Any, Optional
from neo4j import GraphDatabase
from qdrant_client import QdrantClient
from qdrant_client.models import PointStruct, VectorParams, Distance, Filter, FieldCondition, MatchValue
from dotenv import load_dotenv
from core.observability import get_tracer

load_dotenv()
tracer = get_tracer("nornic_db")

class NornicClient:
    """
    Client for interacting with NornicDB (Neo4j + Qdrant).
    Implements True GraphRAG with transactional syncing and relationship traversal.
    """
    
    def __init__(self):
        # Neo4j config
        neo4j_uri = os.getenv("NEO4J_URI", "bolt://localhost:7687")
        neo4j_user = os.getenv("NEO4J_USER", "neo4j")
        neo4j_password = os.getenv("NEO4J_PASSWORD", "password")
        
        self.use_fallback = False
        self.fallback_file = "nornic_fallback.json"
        
        try:
            self.driver = GraphDatabase.driver(neo4j_uri, auth=(neo4j_user, neo4j_password))
            # Test connection
            with self.driver.session() as session:
                session.run("RETURN 1")
            
            # Qdrant config
            qdrant_url = os.getenv("QDRANT_URL", "http://localhost:6333")
            self.qdrant = QdrantClient(url=qdrant_url, timeout=5)
            # Unified collection name
            self.collection_name = os.getenv("QDRANT_COLLECTION", "knowledge_base")
            self._init_qdrant()
            print(f"✅ Connected to NornicDB (Neo4j + Qdrant) | Collection: {self.collection_name}")
        except Exception as e:
            print(f"⚠️ NornicDB connection failed: {e}. Switching to Local Fallback.")
            self.use_fallback = True
            self.driver = None
            self.qdrant = None

    def _init_qdrant(self):
        try:
            collections = self.qdrant.get_collections().collections
            exists = any(c.name == self.collection_name for c in collections)
            if not exists:
                self.qdrant.create_collection(
                    collection_name=self.collection_name,
                    vectors_config=VectorParams(size=768, distance=Distance.COSINE) # Nomic-embed dim
                )
        except Exception as e:
            print(f"Qdrant init error: {e}")

    def _extract_entities(self, content: str) -> List[Dict[str, str]]:
        """Extract entities and their types from content using a fast local model."""
        from core.inference import get_shared_inference_client
        client = get_shared_inference_client()

        # Use a model specifically for extraction if configured
        extraction_model = os.getenv("EXTRACTION_MODEL_NAME", os.getenv("MODEL_NAME"))

        prompt = f"""Extract key entities from the following text. Focus on Organizations, People, Technologies, Products, and Research Concepts.
For each entity, provide its name and a clear category.

TEXT:
{content[:3000]}

Output ONLY a JSON array of objects: [{{"name": "Entity Name", "type": "Category"}}, ...]"""

        try:
            # We use a lower timeout or faster model if possible
            res_content, _ = client.chat(
                prompt,
                system_prompt="You are a precise entity extraction assistant. Output valid JSON only. Do not explain.",
                model=extraction_model
            )

            # Clean up potential markdown code blocks
            if "```" in res_content:
                res_content = res_content.split("```")[1].replace("json", "").strip()

            entities = json.loads(res_content)
            if isinstance(entities, list):
                return entities
            return []
        except Exception as e:
            print(f"Entity extraction failed: {e}")
            return []

    @tracer.start_as_current_span("nornic_upsert")
    def upsert_knowledge(self, content: str, vector: List[float], metadata: Dict[str, Any], workspace_id: str = "default"):
        """
        Stores content in Qdrant and creates a node in Neo4j with transactional syncing.
        Also performs entity extraction to build the knowledge graph.
        """
        doc_id = metadata.get("id") or hashlib.md5((content + workspace_id).encode()).hexdigest()
        payload = {"content": content, "workspace_id": workspace_id, **metadata}
        
        if self.use_fallback:
            self._upsert_fallback(content, payload)
            return

        # 1. Extract Entities (Pre-transaction so we don't hold lock during LLM call)
        entities = self._extract_entities(content)

        # 2. Transactional Write (The Lettria Method)
        with self.driver.session() as session:
            tx = session.begin_transaction()
            try:
                # a. Create Chunk node in Neo4j
                tx.run(
                    "MERGE (c:Chunk {id: $id}) "
                    "SET c.content = $content, c.url = $url, c.workspace_id = $workspace_id, c.timestamp = timestamp()",
                    id=doc_id,
                    content=content, # Store full content for retrieval
                    url=metadata.get("url", "unknown"),
                    workspace_id=workspace_id
                )

                # b. Create Entity nodes and relationships
                for ent in entities:
                    name = ent.get("name")
                    etype = ent.get("type", "Concept")
                    if name:
                        tx.run(
                            "MERGE (e:Entity {name: $name, workspace_id: $ws}) "
                            "ON CREATE SET e.type = $type "
                            "WITH e "
                            "MATCH (c:Chunk {id: $cid}) "
                            "MERGE (c)-[:MENTIONS]->(e)",
                            name=name,
                            ws=workspace_id,
                            type=etype,
                            cid=doc_id
                        )

                # c. Store in Qdrant
                self.qdrant.upsert(
                    collection_name=self.collection_name,
                    points=[PointStruct(id=doc_id, vector=vector, payload=payload)]
                )

                # d. Commit Neo4j
                tx.commit()
                # print(f"Successfully ingested chunk {doc_id} with {len(entities)} entities.")
            except Exception as e:
                print(f"Upsert failed, rolling back: {e}")
                tx.rollback()
                # Best effort cleanup of Qdrant if it somehow succeeded but tx failed
                try:
                    self.qdrant.delete(collection_name=self.collection_name, points_selector=[doc_id])
                except: pass
                raise e

    def _upsert_fallback(self, content: str, metadata: Dict[str, Any]):
        data = []
        if os.path.exists(self.fallback_file):
            try:
                with open(self.fallback_file, "r") as f:
                    data = json.load(f)
            except: pass
        
        data.append({"content": content, "metadata": metadata})
        with open(self.fallback_file, "w") as f:
            json.dump(data[-100:], f)

    @tracer.start_as_current_span("graph_search")
    def graph_search(self, vector: List[float], workspace_id: str = "default", limit: int = 5) -> List[Dict[str, Any]]:
        """
        True GraphRAG Retrieval:
        1. Vector search to find entry nodes (Chunks).
        2. Graph traversal to pull multi-hop context (Entities and related Chunks).
        3. Return enriched context.
        """
        if self.use_fallback or self.qdrant is None:
            return []

        # 1. Vector Search for Entry Nodes
        query_filter = Filter(
            must=[FieldCondition(key="workspace_id", match=MatchValue(value=workspace_id))]
        )

        try:
            vector_results = self.qdrant.query_points(
                collection_name=self.collection_name,
                query=vector,
                limit=limit,
                query_filter=query_filter
            )
            entry_node_ids = [str(point.id) for point in vector_results.points]

            if not entry_node_ids:
                return []

            # 2. Neo4j Traversal for Multi-hop Context
            with self.driver.session() as session:
                # This query finds the entry chunks, their mentioned entities,
                # and other chunks mentioning those same entities.
                cypher = """
                MATCH (c:Chunk)
                WHERE c.id IN $ids AND c.workspace_id = $ws

                OPTIONAL MATCH (c)-[:MENTIONS]->(e:Entity)
                OPTIONAL MATCH (e)<-[:MENTIONS]-(related:Chunk)
                WHERE related.workspace_id = $ws AND related.id <> c.id

                RETURN
                    c.id AS id,
                    c.content AS content,
                    c.url AS url,
                    collect(DISTINCT e.name) AS entities,
                    collect(DISTINCT related.content) AS related_content
                """
                graph_results = session.run(cypher, ids=entry_node_ids, ws=workspace_id)

                enriched_results = []
                for record in graph_results:
                    # Combine direct content with structural context
                    structural_context = ""
                    if record["entities"]:
                        structural_context += f"Mentions: {', '.join(record['entities'])}. "

                    # Add a bit of related content if available
                    if record["related_content"]:
                        # Take only a few snippets of related content to avoid bloat
                        snippets = [rc[:200] + "..." for rc in record["related_content"][:2]]
                        structural_context += f"Related info: {' | '.join(snippets)}"

                    enriched_results.append({
                        "id": record["id"],
                        "content": record["content"],
                        "url": record["url"],
                        "structural_context": structural_context,
                        "workspace_id": workspace_id
                    })

                return enriched_results

        except Exception as e:
            print(f"Graph search failed: {e}")
            # Fallback to pure vector search
            return self.hybrid_search(vector, limit=limit, workspace_id=workspace_id)

    def hybrid_search(self, vector: List[float], limit: int = 5, workspace_id: Optional[str] = None) -> List[Dict[str, Any]]:
        """Standard vector search as fallback."""
        if self.use_fallback or self.qdrant is None:
            return []

        query_filter = None
        if workspace_id:
            query_filter = Filter(must=[FieldCondition(key="workspace_id", match=MatchValue(value=workspace_id))])

        try:
            results = self.qdrant.query_points(
                collection_name=self.collection_name,
                query=vector,
                limit=limit,
                query_filter=query_filter
            )
            return [point.payload for point in results.points]
        except Exception as e:
            print(f"[Warning] Qdrant search failed: {e}")
            return []

    def close(self):
        if self.driver:
            self.driver.close()
