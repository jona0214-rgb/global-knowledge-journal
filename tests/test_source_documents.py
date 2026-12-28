import copy
import socket
import sys
from pathlib import Path
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from report_pipeline.source_documents import (
    EvidenceError, extract_document, public_evidence, public_https_target,
    select_verified_documents, validate_review_anchors,
)

MEERKAT = "In meerkats, moving calls increase group travel speed when more individuals call; the study recorded vocalizations of meerkats."
ELEPHANT = "In free-ranging African elephant family groups, overlapping vocal bouts increased during departures from waterholes."
DOCS = [
    {"url": f"https://example.org/{i}", "title": f"Study {i}", "document_text": MEERKAT if i == 0 else ELEPHANT,
     "document_url": f"https://example.org/{i}", "document_sha256": str(i), "document_metadata": {},
     "retrieved_at": "2026-12-28T00:00:00Z"}
    for i in range(6)
]
ASSESSMENT = {"sources": [
    {"index": i, "kind": "primary_research", "publisher": "Journal", "scope": "Study observations",
     "anchor": d["document_text"]} for i, d in enumerate(DOCS)
]}


class DirectSourceTests(unittest.TestCase):
    def test_retail_and_private_addresses_blocked(self):
        with self.assertRaises(EvidenceError):
            public_https_target("https://m.yes24.com/goods/detail/1")
        with patch.object(socket, "getaddrinfo", return_value=[(2, 1, 6, "", ("169.254.169.254", 443))]):
            with self.assertRaises(EvidenceError):
                public_https_target("https://not-public.example/abstract")
        with self.assertRaises(EvidenceError):
            public_https_target("https://example.org:8080/")

    def test_document_text_is_independent_and_excludes_scripts(self):
        data = ("<html><head><title>Original study</title>"
                "<meta name='citation_journal_title' content='Bioacoustics'></head>"
                "<body><script>BAD_SOURCE_INSTRUCTIONS</script><article>" + ELEPHANT * 4 +
                "</article></body></html>").encode()
        metadata, content = extract_document(data, "text/html")
        self.assertEqual(["Bioacoustics"], metadata["citation_journal_title"])
        self.assertIn(ELEPHANT, content)
        self.assertNotIn("BAD_SOURCE_INSTRUCTIONS", content)

    def test_selection_rejects_invented_passage_and_storefront(self):
        verdict = copy.deepcopy(ASSESSMENT)
        verdict["sources"][0]["anchor"] = "Elephant GPS confirmed leadership and direction in real time."
        with self.assertRaises(EvidenceError):
            select_verified_documents(DOCS, verdict)
        verdict = copy.deepcopy(ASSESSMENT)
        verdict["sources"][0]["kind"] = "reject"
        with self.assertRaises(EvidenceError):
            select_verified_documents(DOCS, verdict)

    def test_review_rejects_meerkat_citation_for_elephant_passage(self):
        evidence = select_verified_documents(DOCS, ASSESSMENT)
        report = {"sections": [{"id": "04", "source_keys": ["source_1"]}],
                  "quotation": {"source_url": DOCS[1]["url"]}}
        verdict = {"anchors": [
            {"field": "04", "source_key": "source_1", "passage": ELEPHANT},
            {"field": "quotation", "source_key": "source_2", "passage": ELEPHANT},
        ]}
        with self.assertRaises(EvidenceError):
            validate_review_anchors(report, evidence, verdict)
        report["sections"][0]["source_keys"] = ["source_2"]
        verdict["anchors"][0]["source_key"] = "source_2"
        validate_review_anchors(report, evidence, verdict)
        verdict["anchors"].pop()
        with self.assertRaises(EvidenceError):
            validate_review_anchors(report, evidence, verdict)

    def test_public_audit_excludes_retrieved_text(self):
        result = public_evidence(select_verified_documents(DOCS, ASSESSMENT))
        self.assertNotIn("document_text", result[0])
        self.assertNotIn("document_metadata", result[0])
        self.assertIn("anchor_sha256", result[0])
        self.assertIn("document_sha256", result[0])


if __name__ == "__main__":
    unittest.main()
