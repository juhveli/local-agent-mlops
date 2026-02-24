"""
Deep Research Agent - Autonomous multi-source research with iterative query refinement.
Upgraded with True GraphRAG, Trafilatura scraping, and Fact-Sheet synthesis.
"""
import os
import sys
import asyncio
import hashlib
import json
import trafilatura
from typing import List, Dict, Any, Set
from urllib.parse import urlparse

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from openai import AsyncOpenAI
from opentelemetry import trace
from tavily import TavilyClient
from duckduckgo_search import DDGS
from dotenv import load_dotenv

from core.nornic_client import NornicClient
from core.embeddings import get_embedding
from core.inference import get_shared_inference_client
from core.ingestion import PDFIngestor

load_dotenv()

# Initialize Phoenix tracing
try:
    from phoenix.otel import register
    register(project_name="deep-research-agent", endpoint="http://localhost:6006/v1/traces")
except ImportError:
    pass

tracer = trace.get_tracer("deep_research_agent")

HIGH_AUTHORITY_DOMAINS = [
    "wikipedia.org", "bbc.com", "cnn.com", "reuters.com", "nytimes.com",
    "washingtonpost.com", "theguardian.com", "npr.org", "bloomberg.com",
    "forbes.com", "wsj.com", "cnbc.com", "gov", "edu", "arxiv.org", "nature.com"
]

class DeepResearchAgent:
    """
    Autonomous agent with iterative query refinement and GraphRAG integration.
    """

    def __init__(self):
        # LLM Client (LM Studio)
        self.llm = AsyncOpenAI(
            base_url=os.getenv("LM_STUDIO_URL", "http://localhost:1234/v1"),
            api_key="lm-studio"
        )
        self.model = os.getenv("MODEL_NAME", "qwen3-30b-a3b-thinking-2507-mlx")
        self.fast_model = os.getenv("EXTRACTION_MODEL_NAME", self.model)
        self.rerank_model = os.getenv("RERANK_MODEL_NAME", self.model)
        
        # Search Clients
        self.tavily = TavilyClient(api_key=os.getenv("TAVILY_API_KEY"))
        
        # NornicClient for unified storage and graph retrieval
        self.nornic = NornicClient()
        self.pdf_ingestor = PDFIngestor()
        
        # HTTP Client for Async requests
        import httpx
        self.http_client = httpx.AsyncClient(timeout=30.0)

    def _clean_json(self, content: str) -> str:
        """Strip markdown code blocks from JSON string."""
        if "```" in content:
            # Find the first and last backticks
            start = content.find("```")
            end = content.rfind("```")
            if start != -1 and end != -1:
                content = content[start+3:end].strip()
                if content.startswith("json"):
                    content = content[4:].strip()
        return content.strip()

    @tracer.start_as_current_span("decompose_query")
    async def decompose_query(self, query: str) -> List[str]:
        """Decompose a complex query into intent-focused search queries and extract entities."""
        span = trace.get_current_span()
        
        prompt = f"""You are a research query planner. Decompose the user query into 3-5 focused search queries.
Identify the core entities (People, Places, Tech, Companies) mentioned.

USER QUERY: {query}

Output ONLY a JSON object:
{{
  "queries": ["query 1", "query 2"],
  "entities": ["entity 1", "entity 2"]
}}"""

        try:
            response = await self.llm.chat.completions.create(
                model=self.fast_model,
                messages=[{"role": "user", "content": prompt}],
                temperature=0.2
            )
            content = self._clean_json(response.choices[0].message.content)
            data = json.loads(content)
            span.set_attribute("query.decomposed_count", len(data.get("queries", [])))
            return data.get("queries", [query])[:5]
        except Exception:
            return [query]

    @tracer.start_as_current_span("search_web")
    async def search_web(self, query: str, num_results: int = 3, provider: str = "tavily", search_depth: str = "basic", include_domains: List[str] = []) -> List[Dict[str, str]]:
        """Search and extract high-quality content using Trafilatura."""
        span = trace.get_current_span()
        
        search_query = query
        if any(word in query.lower() for word in ["research", "study", "paper", "technical"]):
             search_query += " (filetype:pdf OR research)"

        results = []
        try:
            if provider == "duckduckgo":
                with DDGS() as ddgs:
                    ddg_results = list(ddgs.text(search_query, max_results=num_results * 2))
                    for item in ddg_results:
                        results.append({"title": item.get("title", ""), "url": item.get("href", ""), "content": item.get("body", "")})
            else:
                tavily_params = {"query": search_query, "max_results": num_results, "search_depth": search_depth}
                if include_domains: tavily_params["include_domains"] = include_domains

                response = self.tavily.search(**tavily_params)
                for item in response.get("results", []):
                    results.append({"title": item.get("title", ""), "url": item.get("url", ""), "content": item.get("content", "")})

            # Deep Scraping with Trafilatura
            scraping_tasks = []
            for res in results:
                scraping_tasks.append(self._scrape_url(res["url"]))

            scraped_contents = await asyncio.gather(*scraping_tasks)

            for i, content in enumerate(scraped_contents):
                if content and len(content) > len(results[i]["content"]):
                    results[i]["content"] = content
                    results[i]["scraped"] = True

            return results[:num_results]
        except Exception as e:
            print(f"Search Error: {e}")
            return []

    async def _scrape_url(self, url: str) -> str:
        """Use trafilatura to extract clean content from a URL."""
        try:
            if url.lower().endswith(".pdf"):
                return ""

            downloaded = await asyncio.to_thread(trafilatura.fetch_url, url)
            if downloaded:
                result = await asyncio.to_thread(trafilatura.extract, downloaded, include_comments=False, include_tables=True)
                return result or ""
            return ""
        except:
            return ""

    @tracer.start_as_current_span("store_and_chunk")
    async def store_knowledge(self, content: str, metadata: Dict[str, Any], workspace_id: str = "default"):
        """Chunk and store in NornicDB, with special handling for PDFs."""
        url = metadata.get("url", "")
        
        if url.lower().endswith(".pdf"):
            try:
                resp = await self.http_client.get(url)
                if resp.status_code == 200:
                    await asyncio.to_thread(self.pdf_ingestor.process, resp.content, os.path.basename(urlparse(url).path), workspace_id=workspace_id)
                    return
            except Exception as e:
                print(f"Failed to ingest discovered PDF {url}: {e}")

        if content:
            chunks = self._semantic_chunk_text(content)
            for i, chunk in enumerate(chunks):
                embedding = await asyncio.to_thread(get_embedding, chunk)
                chunk_metadata = {**metadata, "chunk_index": i}
                await asyncio.to_thread(self.nornic.upsert_knowledge, chunk, embedding, chunk_metadata, workspace_id=workspace_id)

    def _semantic_chunk_text(self, text: str, target_size: int = 1200) -> List[str]:
        """Respects paragraph boundaries."""
        paragraphs = text.split('\n\n')
        chunks = []
        current_chunk = []
        current_length = 0
        for p in paragraphs:
            if current_length + len(p) > target_size and current_chunk:
                chunks.append("\n\n".join(current_chunk))
                current_chunk = []
                current_length = 0
            current_chunk.append(p)
            current_length += len(p)
        if current_chunk:
            chunks.append("\n\n".join(current_chunk))
        return chunks

    @tracer.start_as_current_span("rerank_context")
    async def rerank(self, query: str, results: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """Use fast model to rerank retrieved graph context."""
        if not results: return []
        
        context_block = "\n".join([f"[{i}] {r['content'][:500]}" for i, r in enumerate(results)])
        prompt = f"""Score the following search results for relevance to: "{query}"
Return ONLY a JSON array of indices sorted by relevance. Discard irrelevant ones.

RESULTS:
{context_block}"""

        try:
            response = await self.llm.chat.completions.create(
                model=self.fast_model,
                messages=[{"role": "user", "content": prompt}],
                temperature=0.0
            )
            content = self._clean_json(response.choices[0].message.content)
            indices = json.loads(content)
            reranked = [results[idx] for idx in indices if isinstance(idx, int) and 0 <= idx < len(results)]
            return reranked if reranked else results[:5]
        except:
            return results[:5]

    @tracer.start_as_current_span("fact_sheet_synthesis")
    async def synthesize(self, query: str, sources: List[Dict[str, str]]) -> str:
        """Two-phase synthesis: Fact Extraction then Narrative Construction."""
        if not sources: return "No sources found."
        
        context = "\n---\n".join([f"[SOURCE {i}] {s['content'][:2000]}" for i, s in enumerate(sources, 1)])
        
        try:
            # Phase 1: Extraction
            extract_prompt = f"Extract a bulleted Fact Sheet from sources to answer: '{query}'. Include source IDs in brackets.\n\nSOURCES:\n{context}"
            extract_resp = await self.llm.chat.completions.create(model=self.model, messages=[{"role": "user", "content": extract_prompt}], temperature=0.0)
            fact_sheet = extract_resp.choices[0].message.content

            # Phase 2: Synthesis
            synth_prompt = f"Write a research report based ONLY on this Fact Sheet. Maintain citations [1], [2].\n\nFACT SHEET:\n{fact_sheet}"
            synth_resp = await self.llm.chat.completions.create(model=self.model, messages=[{"role": "user", "content": synth_prompt}], temperature=0.3)
            return synth_resp.choices[0].message.content
        except Exception as e:
            return f"Synthesis failed: {e}"

    async def research(self, query: str, max_iterations: int = 3, provider: str = "tavily", search_depth: str = "basic", include_domains: List[str] = [], workspace_id: str = "default") -> Dict[str, Any]:
        """Iterative Research Loop with Graph Feedback."""
        span = trace.get_current_span()
        
        searched_queries = set()
        all_found_urls = set()
        
        target_domains = include_domains
        if include_domains and "HIGH_AUTHORITY" in include_domains:
             target_domains = HIGH_AUTHORITY_DOMAINS

        queries = await self.decompose_query(query)
        
        for iteration in range(max_iterations):
            search_tasks = []
            current_queries = []

            for q in queries:
                if q in searched_queries or len(searched_queries) > 10: continue
                searched_queries.add(q)
                current_queries.append(q)
                search_tasks.append(self.search_web(q, provider=provider, search_depth=search_depth, include_domains=target_domains))

            if not search_tasks: break
            results_list = await asyncio.gather(*search_tasks)
            
            new_sources = []
            for q, results in zip(current_queries, results_list):
                for res in results:
                    if res["url"] not in all_found_urls:
                        all_found_urls.add(res["url"])
                        res["query"] = q
                        new_sources.append(res)
            
            if new_sources:
                storage_tasks = [self.store_knowledge(s["content"], {"url": s["url"], "title": s["title"], "query": s["query"]}, workspace_id) for s in new_sources]
                await asyncio.gather(*storage_tasks)

            # Check if we have enough info via Graph Search
            query_vector = await asyncio.to_thread(get_embedding, query)
            graph_context = await asyncio.to_thread(self.nornic.graph_search, query_vector, workspace_id=workspace_id, limit=10)

            relevance_prompt = f"Do we have enough information to answer '{query}'? Findings: " + "\n".join([c["content"][:200] for c in graph_context[:5]]) + "\n\nReturn JSON: {\"enough\": bool, \"new_queries\": []}"
            try:
                rel_resp = await self.llm.chat.completions.create(model=self.fast_model, messages=[{"role": "user", "content": relevance_prompt}], temperature=0.1)
                rel_content = self._clean_json(rel_resp.choices[0].message.content)
                rel_data = json.loads(rel_content)
                if rel_data.get("enough") or iteration == max_iterations - 1: break
                queries = rel_data.get("new_queries", [])
            except: break

        # Final Graph-Enriched Retrieval
        query_vector = await asyncio.to_thread(get_embedding, query)
        final_context = await asyncio.to_thread(self.nornic.graph_search, query_vector, workspace_id=workspace_id, limit=15)

        reranked_context = await self.rerank(query, final_context)
        answer = await self.synthesize(query, reranked_context)
        
        return {
            "answer": answer,
            "sources": reranked_context,
            "visualizations": []
        }
