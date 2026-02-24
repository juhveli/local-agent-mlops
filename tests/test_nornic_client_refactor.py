import unittest
from unittest.mock import MagicMock, patch
import hashlib
import json

# Mocking modules before import
import sys
mock_phoenix = MagicMock()
sys.modules['phoenix'] = mock_phoenix
sys.modules['phoenix.otel'] = mock_phoenix

from core.nornic_client import NornicClient

class TestNornicClient(unittest.TestCase):
    @patch('core.nornic_client.GraphDatabase')
    @patch('core.nornic_client.QdrantClient')
    def setUp(self, mock_qdrant, mock_neo4j):
        self.mock_qdrant_instance = mock_qdrant.return_value
        self.mock_neo4j_driver = mock_neo4j.driver.return_value

        # Setup mock for get_collections
        self.mock_qdrant_instance.get_collections.return_value.collections = []

        self.client = NornicClient()
        self.client.driver = self.mock_neo4j_driver
        self.client.qdrant = self.mock_qdrant_instance

    @patch('core.nornic_client.NornicClient._extract_entities')
    def test_upsert_knowledge_transactional(self, mock_extract):
        mock_extract.return_value = [{"name": "Apple", "type": "Company"}]

        mock_session = MagicMock()
        self.mock_neo4j_driver.session.return_value.__enter__.return_value = mock_session
        mock_tx = MagicMock()
        mock_session.begin_transaction.return_value = mock_tx

        content = "Apple is a company."
        vector = [0.1] * 768
        metadata = {"url": "http://apple.com"}
        workspace_id = "test_ws"

        self.client.upsert_knowledge(content, vector, metadata, workspace_id)

        # Verify Neo4j calls
        self.assertTrue(mock_tx.run.called)
        # Verify Qdrant calls
        self.assertTrue(self.mock_qdrant_instance.upsert.called)
        # Verify commit
        self.assertTrue(mock_tx.commit.called)

    @patch('core.nornic_client.NornicClient._extract_entities')
    def test_upsert_knowledge_rollback(self, mock_extract):
        mock_extract.return_value = []

        mock_session = MagicMock()
        self.mock_neo4j_driver.session.return_value.__enter__.return_value = mock_session
        mock_tx = MagicMock()
        mock_session.begin_transaction.return_value = mock_tx

        # Make Qdrant fail
        self.mock_qdrant_instance.upsert.side_effect = Exception("Qdrant error")

        content = "Test content"
        vector = [0.1] * 768

        with self.assertRaises(Exception):
            self.client.upsert_knowledge(content, vector, {}, "test_ws")

        # Verify rollback
        self.assertTrue(mock_tx.rollback.called)
        # Verify delete best effort
        self.assertTrue(self.mock_qdrant_instance.delete.called)

    def test_graph_search(self):
        # Mock Qdrant results
        mock_vector_results = MagicMock()
        mock_point = MagicMock()
        mock_point.id = "doc1"
        mock_vector_results.points = [mock_point]
        self.mock_qdrant_instance.query_points.return_value = mock_vector_results

        # Mock Neo4j results
        mock_session = MagicMock()
        self.mock_neo4j_driver.session.return_value.__enter__.return_value = mock_session

        mock_record = {
            "id": "doc1",
            "content": "Apple content",
            "url": "http://apple.com",
            "entities": ["Apple"],
            "related_content": ["Related to Apple"]
        }
        mock_session.run.return_value = [mock_record]

        results = self.client.graph_search([0.1]*768, workspace_id="test_ws")

        self.assertEqual(len(results), 1)
        self.assertEqual(results[0]["id"], "doc1")
        self.assertIn("Mentions: Apple", results[0]["structural_context"])

if __name__ == '__main__':
    unittest.main()
