import unittest
from unittest.mock import MagicMock, patch
import base64

# Mocking modules before import
import sys
mock_phoenix = MagicMock()
sys.modules['phoenix'] = mock_phoenix
sys.modules['phoenix.otel'] = mock_phoenix

from core.ingestion import PDFIngestor

class TestPDFIngestor(unittest.TestCase):
    @patch('core.ingestion.get_shared_inference_client')
    @patch('core.ingestion.NornicClient')
    @patch('core.ingestion.fitz')
    def test_process_pdf_optimized(self, mock_fitz, mock_nornic, mock_inference):
        mock_nornic_instance = mock_nornic.return_value
        mock_inference_client = mock_inference.return_value
        mock_doc = mock_fitz.open.return_value

        ingestor = PDFIngestor()

        with patch('core.ingestion.get_embedding') as mock_embed:
            mock_embed.return_value = [0.1] * 768

            # Mock page
            mock_page = MagicMock()
            mock_page.get_text.return_value = "Sample text from PDF"
            mock_page.get_images.return_value = [(123, 0, 0, 0, 0)] # xref
            mock_doc.__len__.return_value = 1
            mock_doc.__getitem__.return_value = mock_page
            mock_doc.extract_image.return_value = {"image": b"fake_image_bytes"}

            mock_inference_client.chat.return_value = ("Image of a chart", None)

            count = ingestor.process(b"fake_pdf_bytes", "test.pdf")

            self.assertTrue(count > 0)
            mock_page.get_text.assert_called_with("text")
            self.assertTrue(mock_inference_client.chat.called)
            self.assertTrue(mock_nornic_instance.upsert_knowledge.called)

if __name__ == '__main__':
    unittest.main()
