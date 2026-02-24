import sys
import os
import asyncio
import json
import hashlib
from fastapi import FastAPI, HTTPException, UploadFile, File
from fastapi.middleware.cors import CORSMiddleware
from sse_starlette.sse import EventSourceResponse
from collections import defaultdict
from urllib.parse import urlparse

# Add root to sys.path
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from apps.deep_research.agent import DeepResearchAgent
from apps.chat.agent import ChatAgent
from apps.api.models import ResearchRequest, ResearchResponse, ChatRequest, ChatResponse
from core.nornic_client import NornicClient
from core.ingestion import PDFIngestor

app = FastAPI(title="Local Agent MLOps API")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"], # Simplified for overhaul
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Shared instances
deep_research_agent = DeepResearchAgent()
chat_agent = ChatAgent()
nornic_client = NornicClient()
pdf_ingestor = PDFIngestor()

@app.get("/health")
async def health_check():
    return {"status": "ok", "service": "agent-ops-api"}

@app.post("/api/research", response_model=ResearchResponse)
async def run_research(request: ResearchRequest):
    try:
        result = await deep_research_agent.research(
            request.query,
            max_iterations=request.max_iterations,
            provider=request.provider,
            search_depth=request.search_depth,
            include_domains=request.include_domains,
            workspace_id=request.workspace_id
        )
        
        sources_list = []
        for i, s in enumerate(result.get("sources", []), 1):
            sources_list.append({
                "id": i,
                "url": s.get("url", ""),
                "title": s.get("title", "Source"),
                "content": s.get("content", "")[:500],
                "query": s.get("query", "")
            })

        return ResearchResponse(
            answer=result["answer"],
            sources=sources_list,
            visualizations=result.get("visualizations", []),
            trace_id="trace-" + hashlib.md5(request.query.encode()).hexdigest()[:8]
        )
    except Exception as e:
        import traceback
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=str(e))

@app.post("/api/upload")
async def upload_file(file: UploadFile = File(...), workspace_id: str = "default"):
    if file.content_type != "application/pdf":
        raise HTTPException(status_code=400, detail="Only PDF files are supported.")

    MAX_SIZE = 10 * 1024 * 1024 # Increased to 10MB
    try:
        contents = await file.read()
        if len(contents) > MAX_SIZE:
             raise HTTPException(status_code=400, detail="File too large.")

        # PDFIngestor is now optimized with PyMuPDF
        chunk_count = await asyncio.to_thread(pdf_ingestor.process, contents, file.filename, workspace_id=workspace_id)
        return {"status": "ok", "message": f"Ingested {file.filename}", "chunks": chunk_count}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@app.post("/api/chat", response_model=ChatResponse)
async def chat(request: ChatRequest):
    try:
        response = await asyncio.to_thread(chat_agent.chat, request.message, workspace_id=request.workspace_id)
        return ChatResponse(
            message=response,
            sources_used=0 # Simplified
        )
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@app.get("/api/memory/graph")
async def get_memory_graph(workspace_id: str = "default"):
    """
    Fetch Knowledge Graph from Neo4j (Chunks and Entities).
    """
    if nornic_client.use_fallback or not nornic_client.driver:
        return {"nodes": [], "links": []}

    try:
        nodes = []
        links = []
        node_ids = set()

        def add_node(id, name, content, group):
            if id not in node_ids:
                nodes.append({"id": id, "name": name, "content": content, "group": group})
                node_ids.add(id)

        with nornic_client.driver.session() as session:
            # 1. Fetch Chunks
            chunks = session.run(
                "MATCH (c:Chunk {workspace_id: $ws}) RETURN c.id AS id, c.url AS url, c.content AS content LIMIT 50",
                ws=workspace_id
            )
            for rec in chunks:
                add_node(rec["id"], os.path.basename(rec["url"]) if rec["url"] else "Chunk", rec["content"][:200], 1)

            # 2. Fetch Entities and MENTIONS relationships
            entities = session.run(
                "MATCH (c:Chunk {workspace_id: $ws})-[r:MENTIONS]->(e:Entity {workspace_id: $ws}) "
                "RETURN c.id AS source, e.name AS target, e.type AS type LIMIT 100",
                ws=workspace_id
            )
            for rec in entities:
                add_node(rec["target"], rec["target"], f"Type: {rec['type']}", 2)
                links.append({"source": rec["source"], "target": rec["target"], "type": "MENTIONS"})

        return {"nodes": nodes, "links": links}
    except Exception as e:
        print(f"Graph fetch error: {e}")
        return {"nodes": [], "links": []}

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8000)
