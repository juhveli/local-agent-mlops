import os
import fitz  # pymupdf
import base64
import json
from typing import List, Dict, Any
from core.inference import get_shared_inference_client
from core.embeddings import get_embedding
from core.nornic_client import NornicClient
from core.observability import get_tracer
from opentelemetry import trace
from concurrent.futures import ThreadPoolExecutor

tracer = get_tracer("ingestion")

class PDFIngestor:
    """
    Optimized PDF Ingestor:
    1. Uses PyMuPDF for direct text and table extraction (fast).
    2. Identifies and extracts images/charts.
    3. Uses Vision LLM ONLY to describe extracted images.
    4. Implements semantic-aware chunking.
    """

    def __init__(self):
        self.inference_client = get_shared_inference_client()
        self.nornic_client = NornicClient()
        self.vision_model = os.getenv("VISION_MODEL_NAME", "qwen3-vl")

    @tracer.start_as_current_span("process_pdf")
    def process(self, file_bytes: bytes, filename: str, workspace_id: str = "default") -> int:
        """
        Process a PDF file and return the number of chunks ingested.
        """
        span = trace.get_current_span()
        span.set_attribute("ingest.filename", filename)

        doc = fitz.open(stream=file_bytes, filetype="pdf")
        span.set_attribute("ingest.page_count", len(doc))

        all_content_parts = []

        # 1. Parallelize page processing
        def process_page(page_num):
            page = doc[page_num]
            page_text = page.get_text("text") # Extract plain text

            # Find images on page
            image_descriptions = []
            image_list = page.get_images(full=True)
            for img_index, img in enumerate(image_list):
                try:
                    xref = img[0]
                    base_image = doc.extract_image(xref)
                    image_bytes = base_image["image"]
                    img_b64 = base64.b64encode(image_bytes).decode("utf-8")

                    description = self._describe_image(img_b64)
                    image_descriptions.append(f"[Figure/Image Description]: {description}")
                except Exception as e:
                    print(f"Error extracting image {img_index} on page {page_num+1}: {e}")

            full_page_content = f"--- Page {page_num+1} ---\n{page_text}"
            if image_descriptions:
                full_page_content += "\n" + "\n".join(image_descriptions)

            return full_page_content

        with ThreadPoolExecutor(max_workers=5) as executor:
            page_contents = list(executor.map(process_page, range(len(doc))))

        full_document_text = "\n\n".join(page_contents)

        # 2. Semantic Chunking
        chunks = self._semantic_chunk_text(full_document_text)
        span.set_attribute("ingest.chunk_count", len(chunks))

        # 3. Embed and Store via NornicClient (which now handles Graph relationships)
        count = 0
        for i, chunk in enumerate(chunks):
            embedding = get_embedding(chunk)
            metadata = {
                "source": filename,
                "url": f"file://{filename}",
                "chunk_index": i,
                "type": "pdf_ingestion"
            }
            # NornicClient now performs transactional sync and entity extraction
            self.nornic_client.upsert_knowledge(chunk, embedding, metadata, workspace_id=workspace_id)
            count += 1

        doc.close()
        return count

    @tracer.start_as_current_span("describe_image")
    def _describe_image(self, image_b64: str) -> str:
        """Use Vision LLM to describe an image/chart."""
        prompt_content = [
            {
                "type": "text",
                "text": "Describe this image or chart found in a research document. Extract any quantitative data, labels, or key trends shown. Be concise but technical."
            },
            {
                "type": "image_url",
                "image_url": {
                    "url": f"data:image/png;base64,{image_b64}"
                }
            }
        ]

        try:
            content, _ = self.inference_client.chat(
                prompt=prompt_content,
                system_prompt="You are a research data assistant.",
                model=self.vision_model
            )
            return content
        except Exception as e:
            return f"[Image description unavailable: {e}]"

    def _semantic_chunk_text(self, text: str, target_size: int = 1200) -> List[str]:
        """
        Simple semantic-aware chunking that respects paragraph and sentence boundaries.
        """
        # Split by paragraph first
        paragraphs = text.split('\n\n')
        chunks = []
        current_chunk = []
        current_length = 0

        for p in paragraphs:
            p = p.strip()
            if not p: continue

            # If a single paragraph is too large, split it by sentences
            if len(p) > target_size * 1.5:
                # Basic sentence splitting
                sentences = p.replace(". ", ".\n").split("\n")
                for s in sentences:
                    if current_length + len(s) > target_size and current_chunk:
                        chunks.append("\n\n".join(current_chunk))
                        current_chunk = []
                        current_length = 0
                    current_chunk.append(s)
                    current_length += len(s)
            else:
                if current_length + len(p) > target_size and current_chunk:
                    chunks.append("\n\n".join(current_chunk))
                    current_chunk = []
                    current_length = 0
                current_chunk.append(p)
                current_length += len(p)

        if current_chunk:
            chunks.append("\n\n".join(current_chunk))

        return chunks
