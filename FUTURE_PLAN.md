# Future Development Roadmap

This document outlines the planned improvements for the Local Agent MLOps application, following the initial implementation of workspace partitioning and enhanced research quality.

## Phase 1: User Interface Enhancements
- [ ] **Workspace Management UI:** Add a dropdown or sidebar to create, select, and delete workspaces.
- [ ] **Interactive Chart Rendering:** Implement a component (using `recharts` or `chart.js`) to render the `visualizations` JSON returned by the research API.
- [ ] **Markdown Export:** Add a "Download Report" button to `ResearchResult.jsx` that generates a formatted PDF or Markdown file.
- [ ] **Source Verification UI:** Show the "Quality Reason" for each source in the research result view to build trust with the user.

## Phase 2: Knowledge Ingestion & Management
- [ ] **Manual Source Seeding:** Allow users to upload multiple PDFs or text files directly into a workspace *before* starting research.
- [ ] **Web Scraping Improvements:** Integrate `trafilatura` for better main-content extraction and noise removal from search results.
- [ ] **Semantic Chunking:** Replace fixed-size chunking in `PDFIngestor` with a semantic chunker to preserve context.

## Phase 3: Advanced Research Capabilities
- [ ] **Multi-Agent Coordination:** Implement a "Critic" agent that reviews the synthesized report and suggests improvements or identifies missing data.
- [ ] **Recursive Search:** Allow the agent to follow "high-value" links found within scraped pages to perform deeper dives.
- [ ] **Relational Data Extraction:** Automatically populate Neo4j with extracted entities and their relationships specific to the research topic.

## Phase 4: Performance & Scalability
- [ ] **Database Migration Scripts:** Provide scripts to migrate existing "global" data into specific workspaces.
- [ ] **Local Model Optimization:** Add support for `vLLM` or `TensorRT-LLM` backends for faster inference during the iterative research process.
- [ ] **Streaming Synthesis:** Update the `/api/research` endpoint to stream the synthesis step so users can see the report being built in real-time.
