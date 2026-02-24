# Improvement Proposals: Scaling for Academic and Market Research

To take this application to the "next level," we must transition from a general-purpose assistant to a high-fidelity research tool. The following proposals focus on data integrity, information quality, and advanced visualization.

## 1. Database Optimization: Workspace Partitioning
**Problem:** A single global database for all research topics leads to "knowledge contamination," where a search for "Apple Market Share" might return results about "Apple Tree Diseases" from a previous unrelated research session.

**Solution:** **Logical Workspaces**.
- **Implementation:** Introduce a `workspace_id` (or `project_id`) for every ingestion and research task.
- **Qdrant:** Use payload filtering on `workspace_id` to ensure vector searches are restricted to the current project.
- **Neo4j:** Apply a `:Project` label or a `workspace_id` property to nodes.
- **Value:** Allows researchers to maintain clean, isolated environments for different clients or academic subjects.

## 2. Advanced Deep Research: High-Fidelity Synthesis
**Problem:** Current synthesis relies on a single LLM pass over truncated source text.

**Proposed Enhancements:**
- **Recursive Scraping:** If a highly relevant source is found, the agent should be able to follow internal links or references to gather "deep" information from that specific domain.
- **Source Grading:** Assign authority scores to sources (e.g., peer-reviewed journals vs. blog posts) and weigh them differently during synthesis.
- **Fact Extraction Phase:** Before the final answer is written, have the model extract a "Fact Sheet" from all sources. The final answer is then written based on the Fact Sheet, ensuring every claim has a direct citation from the extraction phase.

## 3. Information Quality: Semantic Chunking & Multi-Stage Filtering
**Problem:** Fixed-length text truncation (e.g., first 5000 characters) often cuts off critical information or includes irrelevant navigation menus from websites.

**Solutions:**
- **Semantic Chunking:** Instead of fixed lengths, use LLM or specialized models to chunk text based on shifts in topic/meaning.
- **Noise Removal:** Use tools like `trafilatura` or `readability` to strip HTML boilerplate, focusing only on the core article content.
- **Small-Model Relevance Filtering:** Use a fast, inexpensive local model (e.g., Phi-3 or Llama-3-8B) to quickly score 20+ search results, passing only the top 5 "high-quality" chunks to the "heavy" thinking model (e.g., Qwen-30B).

## 4. Automated Visualization & Interactive Reports
**Problem:** Research results are currently text-only, making it difficult to spot trends or relationships quickly.

**Proposed Enhancements:**
- **Trend Detection:** During synthesis, prompt the LLM to output a `visualizations` JSON block containing structured data for charts (e.g., "Market Growth over Time").
- **Interactive Relationship Graphs:** Instead of a generic graph of all documents, generate a **Topic Map** specific to the research query, showing how different concepts (Entities) are linked across sources.
- **Automated Markdown Export:** Generate professional-grade Markdown or PDF reports with table of contents, embedded charts, and a bibliography.

## 5. Manual Source Integration (Future)
**Proposed Enhancement:**
- Allow researchers to "seed" a workspace with their own trusted PDFs or datasets. The Deep Research agent will then use these as "primary sources" before looking at the open web, ensuring the research is grounded in the user's specific context.
