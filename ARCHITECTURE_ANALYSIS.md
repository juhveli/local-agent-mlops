# Architecture Analysis: Current Application Logic

## Overview
The application is a local GraphRAG-enabled Research and Chat system. it leverages local LLMs (via LM Studio/Ollama) and specialized search APIs (Tavily) to perform deep research and context-grounded conversations.

## Process Flow (User Action to Code Function)

```mermaid
graph TD
    User([User]) -->|Inputs Query| UI_Research[ResearchView]
    User -->|Sends Message| UI_Chat[ChatInterface]
    User -->|Uploads PDF| UI_Upload[PDF Upload]

    subgraph API [FastAPI Backend]
        UI_Research -->|POST /api/research| End_Research[/api/research]
        UI_Chat -->|POST /api/chat| End_Chat[/api/chat]
        UI_Upload -->|POST /api/upload| End_Upload[/api/upload]

        End_Research --> DRA[DeepResearchAgent.research]
        End_Chat --> CA[ChatAgent.chat]
        End_Upload --> PI[PDFIngestor.process]
    end

    subgraph Deep Research Logic
        DRA --> Decomp[decompose_query - LLM]
        Decomp --> Search[search_web - Tavily/DDG]
        Search --> Store[store_knowledge - Qdrant]
        Store --> Rel[check_relevance - LLM]
        Rel -->|Iterate if needed| Search
        Rel --> Synth[synthesize - LLM]
        Synth --> FinalResult[Research Result]
    end

    subgraph Chat Logic
        CA --> Ret[retrieve_context]
        Ret --> Hybrid[NornicClient.hybrid_search]
        Hybrid --> Qdrant[(Qdrant)]
        CA --> Gen[generate_response - LLM]
        Gen --> ChatResp[Chat Response]
    end

    subgraph Ingestion Logic
        PI --> OCR[Vision LLM / Text Extraction]
        OCR --> Upsert[NornicClient.upsert_knowledge]
        Upsert --> Qdrant
        Upsert --> Neo4j[(Neo4j)]
    end
```

## Core Functions Description

### apps/deep_research/agent.py
- **`research(query, ...)`**: The main entry point for deep research. It manages the iterative loop of decomposition, searching, and synthesis.
- **`decompose_query(query)`**: Uses an LLM to break a complex user request into 3-5 targeted search queries.
- **`search_web(query, ...)`**: Interacts with Tavily or DuckDuckGo to gather raw content from the web.
- **`check_relevance(query, sources)`**: An LLM-based filter that decides if enough information has been gathered or if more searching is required.
- **`synthesize(query, sources)`**: The final step where an LLM compiles all gathered information into a structured answer with citations.

### apps/chat/agent.py
- **`chat(user_message)`**: Handles conversational state and RAG (Retrieval-Augmented Generation).
- **`_retrieve_context(query)`**: Performs a vector search to find relevant information in the knowledge base before generating a response.

### core/nornic_client.py
- **`upsert_knowledge(content, vector, metadata)`**: Synchronizes data between the vector database (Qdrant) and the graph database (Neo4j).
- **`hybrid_search(vector, ...)`**: Primarily executes vector similarity searches.

### core/ingestion.py
- **`PDFIngestor.process(contents, filename)`**: Handles multi-modal PDF processing, turning pages into text/images and then into searchable embeddings and graph nodes.
