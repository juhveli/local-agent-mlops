"""
GraphRAG Chat Agent - Knowledge-grounded conversational AI.
Upgraded to use True GraphRAG retrieval.
"""
import os
import sys
from typing import List, Dict, Any, Optional
from opentelemetry import trace

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from core.observability import get_tracer
from core.inference import generate_response
from core.embeddings import get_embedding
from core.nornic_client import NornicClient

tracer = get_tracer("chat_agent")

class ChatAgent:
    """
    A conversational agent that grounds responses in knowledge from NornicDB.
    """

    def __init__(self):
        self.conversation_history: List[Dict[str, str]] = []
        self.nornic = NornicClient()
        self.system_prompt = """You are a helpful AI assistant with access to a knowledge base.
When answering questions, use the provided context from the knowledge base when relevant.
The context includes direct text chunks and structural relationships from a graph.
If the context doesn't contain relevant information, you may use your general knowledge but indicate this.
Be concise and helpful. Format responses in Markdown when appropriate."""

    @tracer.start_as_current_span("chat_retrieve_context")
    def _retrieve_context(self, query: str, limit: int = 5, workspace_id: Optional[str] = None) -> List[Dict[str, Any]]:
        """Retrieve relevant documents from NornicDB using True GraphRAG."""
        span = trace.get_current_span()
        span.set_attribute("chat.query", query)
        span.set_attribute("chat.workspace_id", workspace_id or "default")

        if self.nornic.use_fallback:
            import json
            if os.path.exists(self.nornic.fallback_file):
                with open(self.nornic.fallback_file, "r") as f:
                    data = json.load(f)
                return data[:limit]
            return []

        # Embed query and perform Graph Search
        query_vector = get_embedding(query)
        # Use graph_search for multi-hop context
        results = self.nornic.graph_search(query_vector, limit=limit, workspace_id=workspace_id or "default")

        span.set_attribute("chat.retrieved_count", len(results))
        return results

    @tracer.start_as_current_span("chat_generate")
    def chat(self, user_message: str, workspace_id: Optional[str] = None) -> str:
        """
        Process a user message and return an AI response.
        """
        span = trace.get_current_span()
        span.set_attribute("chat.user_message", user_message[:200])
        span.set_attribute("chat.workspace_id", workspace_id or "default")
        
        # 1. Add user message to history
        self.conversation_history.append({"role": "user", "content": user_message})
        
        # 2. Retrieve relevant context
        context_docs = self._retrieve_context(user_message, workspace_id=workspace_id)
        
        # 3. Build context string
        context_str = ""
        if context_docs:
            context_str = "\n\n---\n**Knowledge Base Context:**\n"
            for i, doc in enumerate(context_docs, 1):
                content = doc.get("content", "")[:800]
                struct = doc.get("structural_context", "")
                url = doc.get("url", "")

                context_str += f"\n[{i}] {content}"
                if struct:
                    context_str += f"\n   Graph Context: {struct}"
                if url:
                    context_str += f"\n   Source: {url}"
            context_str += "\n---\n"
        
        # 4. Build messages for LLM
        messages = [{"role": "system", "content": self.system_prompt + context_str}]
        
        # Include last N turns of conversation for memory
        history_window = self.conversation_history[-10:]
        for msg in history_window:
            messages.append(msg)
        
        # 5. Generate response
        response = generate_response(messages)
        
        # 6. Add assistant response to history
        self.conversation_history.append({"role": "assistant", "content": response})
        
        span.set_attribute("chat.response_length", len(response))
        return response

    def clear_history(self):
        """Clear conversation history."""
        self.conversation_history = []
