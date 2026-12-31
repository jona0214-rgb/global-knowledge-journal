from pathlib import Path
import sys
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from report_pipeline.source_evidence import EvidenceError
import generate_report as generator


def candidate_response(start, count):
    return {"id": "test-response", "status": "completed", "output": [
        {"type": "web_search_call", "status": "completed", "action": {
            "type": "search", "sources": [{"type": "url", "url": f"https://example.org/{i}"}
                                          for i in range(start, start + count)]}}]}


def document(candidate, kind="editorial_report"):
    url = candidate["url"]
    return {**candidate, "title": "Verified title", "kind": kind, "publisher": "Verified Publisher",
            "case_evidence": {"role":"firsthand","name":"Wetland project","origin":"Verified Publisher"} if kind=="primary_document" else {"role":"context","name":"","origin":""},
            "document_url": url, "document_metadata": {}, "document_sha256": url,
            "document_text": "Actual original document passage." * 20}


class DiscoveryRecovery(unittest.TestCase):
    def test_bounded_targeted_retry_accumulates_verified_originals(self):
        client = Mock()
        client.responses.create.side_effect = [candidate_response(0, 4), candidate_response(4, 2)]
        seen_batches = []
        def fetch(candidates, **kwargs):
            seen_batches.append(candidates)
            return [document(c, "primary_document" if c["url"].endswith("/5") else "editorial_report")
                    for c in candidates]
        with patch.object(generator, "discover_external_candidates", return_value=[]), \
             patch.object(generator, "retrieve_candidates", side_effect=fetch), \
             patch.object(generator, "assess_source_documents", side_effect=lambda c, t, docs, **kw: docs):
            selected = generator.research_report_sources(client, "2026-12-29", "wetlands")
        self.assertEqual(6, len(selected))
        self.assertEqual(2, client.responses.create.call_count)
        first, second = client.responses.create.call_args_list
        self.assertEqual(["web_search_call.action.sources","web_search_call.results"], first.kwargs["include"])
        self.assertIn("qualified 4", second.kwargs["input"][1]["content"])
        self.assertEqual([4, 2], [len(b) for b in seen_batches])

    def test_spend_no_more_searches_when_qualified(self):
        client = Mock()
        client.responses.create.return_value = candidate_response(0, 24)
        with patch.object(generator, "retrieve_candidates",
                          side_effect=lambda candidates, **kw: [document(c, "primary_document") for c in candidates]) as fetch, \
             patch.object(generator, "assess_source_documents", side_effect=lambda c, t, docs, **kw: docs):
            self.assertEqual(6, len(generator.research_report_sources(client, "2026-12-29", "history")))
        self.assertEqual(1, client.responses.create.call_count)
        self.assertEqual(1, fetch.call_count)

    def test_verified_packet_reused_after_draft_failure(self):
        client = Mock()
        docs = [document({"url": f"https://example.org/{i}", "title": "Source"}) for i in range(6)]
        schema = {"properties": {"sources": {"properties": {
            key: {"properties": {"url": {}, "title": {}, "publisher": {}}}
            for key in generator.API_SOURCE_KEYS}}, "quotation": {"properties": {"kind": {}}}}}
        cache = {}
        with patch.object(generator, "get_openai_client", return_value=client), \
             patch.object(generator, "load_text", return_value="prompt"), \
             patch.object(generator, "build_user_prompt", return_value="user"), \
             patch.object(generator, "load_json", return_value={"schema": {}}), \
             patch.object(generator, "build_api_response_schema", return_value=schema), \
             patch.object(generator, "research_report_sources", return_value=docs) as research, \
             patch.object(generator, "create_report_evidence_plan", return_value={"fields": {}}) as plan, \
             patch.object(generator, "ensure_source_usage_plan", side_effect=lambda c,t,e,p,**kw:(e,p)), \
             patch.object(generator, "repair_missing_source_usage", side_effect=lambda c,r,e,p,**kw:r), \
             patch.object(generator, "parse_report_response", side_effect=[
                 generator.RetryableReportGenerationError("invalid draft"), {}]), \
             patch.object(generator, "validate_source_bindings"):
            with self.assertRaises(generator.RetryableReportGenerationError):
                generator.generate_report_with_api("2026-12-29", {"topic": "history"}, source_cache=cache)
            result = generator.generate_report_with_api("2026-12-29", {"topic": "history"}, source_cache=cache)
        research.assert_called_once()
        plan.assert_called_once()
        self.assertEqual(6, len(result["_retrieved_sources"]))

    def test_metadata_fallback_fills_gap_without_second_paid_search(self):
        client = Mock()
        client.responses.create.return_value = candidate_response(0, 4)
        external = [{"url": f"https://example.org/{i}", "title": "Actual title",
                     "discovery": "europepmc_metadata"} for i in range(4, 7)]
        with patch.object(generator, "discover_external_candidates", return_value=external) as discover, \
             patch.object(generator, "official_candidates", return_value=[]), \
             patch.object(generator, "retrieve_candidates", side_effect=lambda candidates, **kw: [
                 document(c, "primary_document" if c["url"].endswith("/5") else "editorial_report")
                 for c in candidates]), \
             patch.object(generator, "assess_source_documents", side_effect=lambda c, t, docs, **kw: docs):
            result = generator.research_report_sources(client, "2026-12-29", "wetlands", category="자연·환경·지리")
        self.assertEqual(6, len(result))
        self.assertEqual(1, client.responses.create.call_count)
        discover.assert_called_once()
        self.assertTrue(any(d.get("discovery") == "europepmc_metadata" for d in result))

    def test_source_failure_stops_after_two_rounds(self):
        client = Mock()
        client.responses.create.return_value = candidate_response(0, 0)
        with patch.object(generator, "discover_external_candidates", return_value=[]), \
             patch.object(generator, "retrieve_candidates") as retrieve, \
             patch.object(generator, "assess_source_documents") as assess:
            with self.assertRaisesRegex(EvidenceError, "작성·발행을 중단"):
                generator.research_report_sources(client, "2026-12-29", "history")
        self.assertEqual(2, client.responses.create.call_count)
        retrieve.assert_not_called()
        assess.assert_not_called()


if __name__ == "__main__":
    unittest.main()
