from pydantic import BaseModel
from typing import List, Optional, Dict, Any

class ResearchRequest(BaseModel):
    query: str
    max_iterations: int = 3
    provider: str = "tavily"
    search_depth: str = "basic"
    include_domains: List[str] = []
    workspace_id: Optional[str] = "default"

class Source(BaseModel):
    id: int
    url: str
    title: str
    content: str
    query: str

class ResearchResponse(BaseModel):
    answer: str
    sources: List[Source]
    visualizations: Optional[List[Dict[str, Any]]] = None
    trace_id: Optional[str] = None

class ChatRequest(BaseModel):
    message: str
    workspace_id: Optional[str] = "default"

class ChatResponse(BaseModel):
    message: str
    sources_used: int = 0
