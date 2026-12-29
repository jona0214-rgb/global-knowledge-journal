from pathlib import Path
import hashlib
import sys
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import generate_report as generator
from report_pipeline.source_assessment import (
    PREVIEW_CHARS, assessment_views, json_size, preview_text, qualify_assessment,
)
from report_pipeline.source_documents import GAP

ANCHOR = "The original field report records measurements at six distinct wetland monitoring stations."
HIDDEN = "This precise later sentence about a previously unexamined station can only be seen in the full source."
BODY = (ANCHOR + " " + "Wetlands buffer rainfall and retain sediment under variable conditions. " * 70
        + "Methods " + "Published research records the sampling protocol and field measurements. " * 55
        + " " + HIDDEN + " " + "Ecological variation depends on sediment composition and hydrology. " * 90
        + "Results " + "The longitudinal study includes comparison sites and seasonal variation. " * 75
        + "Limitations " + "The field observations do not establish causation. " * 20)[:24000]


def doc(i):
    url = f"https://example.org/{i}"
    return {"url": url, "title": f"Wetland field study {i}", "document_url": url,
            "document_text": BODY, "document_metadata": {"citation_title": [f"Wetland field study {i}"],
                "description": [BODY[:4000]], "citation_author": ["Author"], "citation_journal_title": ["Journal"]},
            "doi_check": {"status": "no_doi_found"}, "document_sha256": hashlib.sha256(BODY.encode()).hexdigest(),
            "retrieved_at": "2026-12-29T00:00:00Z"}


def decision(index, anchor=ANCHOR, kind="primary_document", reason="accepted"):
    return {"index": index, "kind": kind, "publisher": "Journal", "scope": "Wetland observations",
            "anchor": anchor, "reason": reason,
            "case_evidence": {"role":"firsthand","name":"Wetland field survey","origin":"Journal"} if kind=="primary_document" else {"role":"context","name":"","origin":""}}


class SourceAssessmentTests(unittest.TestCase):
    def test_compact_payload_reduces_bytes_and_does_not_change_original(self):
        docs = [doc(i) for i in range(10)]
        views, payload = assessment_views(docs, "wetland")
        legacy = [{**d, "index": i} for i, d in enumerate(docs)]
        self.assertLess(json_size(payload), json_size(legacy)*0.5)
        self.assertTrue(all(p["partial_view"] and len(p["document_text"]) <= PREVIEW_CHARS for p in payload))
        self.assertTrue(all(ANCHOR in p["document_text"] and "description" not in p["document_metadata"] for p in payload))
        for v in views:
            self.assertTrue(all(piece in BODY for piece in v["document_text"].split(GAP)))
        accepted, _, reasons = qualify_assessment(docs, views, {"sources": [decision(i) for i in range(10)]})
        self.assertEqual(10, len(accepted))
        self.assertEqual({"accepted": 10}, reasons)
        self.assertTrue(all(d["document_text"] == BODY and d["document_sha256"] == docs[i]["document_sha256"]
                            for i, d in enumerate(accepted)))

    def test_unseen_anchor_never_accepted_from_compact_view(self):
        docs = [doc(0)]
        views, _ = assessment_views(docs, "wetland")
        self.assertIn(HIDDEN, BODY)
        # Explicitly construct a much smaller exact view to test the evidence gate.
        views[0]["document_text"] = ANCHOR
        accepted, unresolved, _ = qualify_assessment(docs, views, {"sources": [decision(0, HIDDEN)]})
        self.assertFalse(accepted)
        self.assertEqual(docs, unresolved)
        full, _ = assessment_views(docs, "wetland", expanded=True)
        accepted, unresolved, _ = qualify_assessment(docs, full, {"sources": [decision(0, HIDDEN)]})
        self.assertEqual(1, len(accepted))
        self.assertFalse(unresolved)

    def test_duplicate_decisions_and_invented_anchor_fail(self):
        docs = [doc(0), doc(1)]
        views, _ = assessment_views(docs, "wetland")
        selected, _, reasons = qualify_assessment(docs, views, {"sources": [
            decision(0), decision(0), decision(1, "fabricated " * 10)]})
        self.assertFalse(selected)
        self.assertEqual(1, reasons["ambiguous_or_missing_decision"])
        self.assertEqual(1, reasons["invalid_title_publisher_scope_or_anchor"])

    def test_expansion_budget_and_stop_after_sufficient_originals(self):
        docs = [doc(i) for i in range(10)]
        incomplete = [decision(i, "", kind="needs_more", reason="insufficient_excerpt") for i in range(10)]
        budget = {"remaining_expansions": 2}
        with patch.object(generator, "request_source_assessment", return_value={"usage": {"input_tokens": 50}}) as ask, \
             patch.object(generator, "parse_completed_json", side_effect=[
                 {"sources": incomplete}, {"sources": [decision(0), decision(1)]}, {"sources": incomplete}]):
            first = generator.assess_source_documents(Mock(), "wetland", docs, budget=budget)
            second = generator.assess_source_documents(Mock(), "wetland", docs, budget=budget)
        self.assertEqual(2, len(first))
        self.assertFalse(second)
        self.assertEqual(3, ask.call_count)
        self.assertEqual(0, budget["remaining_expansions"])
        self.assertEqual(2, len(ask.call_args_list[1].args[2]))
        self.assertTrue(all(not d["partial_view"] for d in ask.call_args_list[1].args[2]))

    def test_compact_accepted_checkpoint_saved_before_failed_expansion(self):
        docs = [doc(0), doc(1)]
        rows = [decision(0), decision(1, "", kind="needs_more", reason="insufficient_excerpt")]
        checkpoint = Mock()
        with patch.object(generator, "request_source_assessment", return_value={"usage": {"input_tokens": 50}}), \
             patch.object(generator, "parse_completed_json", side_effect=[
                 {"sources": rows}, generator.RetryableReportGenerationError("expanded output incomplete")]):
            with self.assertRaises(generator.RetryableReportGenerationError):
                generator.assess_source_documents(Mock(), "wetland", docs, on_qualified=checkpoint)
        checkpoint.assert_called_once()
        self.assertEqual([docs[0]["url"]], [d["url"] for d in checkpoint.call_args.args[0]])
        retained = checkpoint.call_args.args[0][0]
        self.assertEqual(ANCHOR, BODY[retained["qualification_anchor_start"]:retained["qualification_anchor_end"]])

    def test_no_expansion_when_six_and_direct_adequate(self):
        docs = [doc(i) for i in range(8)]
        rows = [decision(i) for i in range(6)] + [
            decision(i, "", kind="needs_more", reason="insufficient_excerpt") for i in range(6, 8)]
        with patch.object(generator, "request_source_assessment", return_value={"usage": {"input_tokens": 50}}) as ask, \
             patch.object(generator, "parse_completed_json", return_value={"sources": rows}):
            result = generator.assess_source_documents(Mock(), "wetland", docs)
        self.assertEqual(6, len(result))
        ask.assert_called_once()


if __name__ == "__main__":
    unittest.main()
