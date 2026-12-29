from pathlib import Path
import sys
import unittest
from unittest.mock import patch
from urllib.parse import urlsplit, parse_qs

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from report_pipeline import external_discovery as d
from report_pipeline.source_evidence import EvidenceError


class ExternalDiscoveryTests(unittest.TestCase):
    def test_crossref_candidates_are_real_metadata_dois_only(self):
        payload = {"status": "ok", "message": {"items": [
            {"DOI": "10.1234/AbC", "title": ["Actual paper"]},
            {"DOI": "not DOI", "title": ["Bad"]},
            {"DOI": "10.1234/missing", "title": []},
        ]}}
        with patch.object(d, "fetch_json", return_value=payload) as fetch:
            rows = d.crossref_candidates("wetlands field study")
        self.assertEqual([{"url": "https://doi.org/10.1234/abc", "title": "Actual paper",
                           "expected_doi": "10.1234/abc", "discovery": "crossref_metadata"}], rows)
        parts = urlsplit(fetch.call_args.args[0])
        self.assertEqual("api.crossref.org", parts.hostname)
        self.assertEqual(["wetlands field study"], parse_qs(parts.query)["query.bibliographic"])
        self.assertFalse("document_text" in rows[0])

    def test_europepmc_requires_actual_pmcid_not_model_url(self):
        payload = {"resultList": {"result": [{"pmcid": "PMC123456", "title": "Actual study", "doi": "10.1234/x"},
                                               {"pmcid": "https://invented.example", "title": "Bad"}]}}
        with patch.object(d, "fetch_json", return_value=payload) as fetch:
            rows = d.europepmc_candidates("ecology")
        self.assertEqual(1, len(rows))
        self.assertEqual("https://pmc.ncbi.nlm.nih.gov/articles/PMC123456/", rows[0]["url"])
        self.assertIn("OPEN_ACCESS:y", parse_qs(urlsplit(fetch.call_args.args[0]).query)["query"][0])

    def test_discovery_query_from_tool_and_optional_failure(self):
        response = {"output": [{"type": "web_search_call", "status": "completed",
                                "action": {"type": "search", "queries": ["wetland ecology site:epa.gov"]}},
                               {"type": "message", "content": [{"type": "output_text", "text": "invented query"}]}]}
        with patch.object(d, "europepmc_candidates", side_effect=EvidenceError("metadata HTTP 429")) as pmc, \
             patch.object(d, "crossref_candidates", return_value=[{"url": "https://doi.org/10.1234/x"}]) as crossref:
            rows = d.discover_external_candidates(response, "습지", "자연·환경·지리")
        self.assertEqual(1, len(rows))
        pmc.assert_called_once_with("wetland ecosystem function restoration field study")
        crossref.assert_called_once_with("습지 생태계 기능 복원 사례")


if __name__ == "__main__":
    unittest.main()
