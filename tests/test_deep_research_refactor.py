import unittest
from unittest.mock import MagicMock, patch, AsyncMock
import json
import asyncio

# Mocking modules before import
import sys
mock_phoenix = MagicMock()
sys.modules['phoenix'] = mock_phoenix
sys.modules['phoenix.otel'] = mock_phoenix

from apps.deep_research.agent import DeepResearchAgent

class TestDeepResearchAgent(unittest.TestCase):
    def setUp(self):
        with patch('apps.deep_research.agent.AsyncOpenAI'), \
             patch('apps.deep_research.agent.TavilyClient'), \
             patch('apps.deep_research.agent.NornicClient'), \
             patch('apps.deep_research.agent.PDFIngestor'):
            self.agent = DeepResearchAgent()

    @patch('apps.deep_research.agent.get_embedding')
    async def test_research_flow(self, mock_embed):
        mock_embed.return_value = [0.1] * 768

        # Mock LLM responses
        self.agent.llm.chat.completions.create = AsyncMock()

        # Mock Decomposition
        decomp_resp = MagicMock()
        decomp_resp.choices[0].message.content = json.dumps({"queries": ["test query"], "entities": ["test entity"]})

        # Mock Relevance/Guardrails
        rel_resp = MagicMock()
        rel_resp.choices[0].message.content = json.dumps({"enough": True, "new_queries": []})

        # Mock Rerank
        rerank_resp = MagicMock()
        rerank_resp.choices[0].message.content = "[0]"

        # Mock Extraction & Synthesis
        extract_resp = MagicMock()
        extract_resp.choices[0].message.content = "Fact 1 [1]"
        synth_resp = MagicMock()
        synth_resp.choices[0].message.content = "Final Answer"

        self.agent.llm.chat.completions.create.side_effect = [
            decomp_resp, # decompose
            rel_resp,    # relevance
            rerank_resp, # rerank
            extract_resp,# extract
            synth_resp   # synth
        ]

        # Mock Search
        self.agent.search_web = AsyncMock(return_value=[{"title": "T1", "url": "U1", "content": "C1"}])

        # Mock Nornic
        self.agent.nornic.graph_search = MagicMock(return_value=[{"content": "C1", "url": "U1"}])

        result = await self.agent.research("test query")

        self.assertEqual(result["answer"], "Final Answer")
        self.assertTrue(self.agent.search_web.called)
        self.assertTrue(self.agent.nornic.graph_search.called)

    def test_run_research(self):
        asyncio.run(self.test_research_flow())

if __name__ == '__main__':
    unittest.main()
