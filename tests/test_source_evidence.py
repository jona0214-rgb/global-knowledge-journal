import copy
import json
import os
from pathlib import Path
import sys
import unittest
from types import SimpleNamespace
from unittest.mock import patch, Mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from report_pipeline.source_evidence import EvidenceError, extract_evidence, validate_source_bindings
import generate_report as generator
import run_daily_report as runner


def search_response():
    lines = [f"Publisher {i}: a specific summary of retrieved research with scope and limitations; source cited here.\n" for i in range(8)]
    annotations = []
    pos = 0
    for i, line in enumerate(lines):
        annotations.append({
            "type": "url_citation", "url": f"https://example.org/article/{i}", "title": f"Source {i}",
            "start_index": pos + len(line) - 12, "end_index": pos + len(line) - 1,
        })
        pos += len(line)
    return {
        "status": "completed",
        "output": [
            {"type": "web_search_call", "status": "completed"},
            {"type": "message", "content": [{"type": "output_text", "text": "".join(lines), "annotations": annotations}]},
        ],
    }


def grounded_report():
    evidence = extract_evidence(search_response())
    for item in evidence:
        item.update(document_text="Original source passage with research observations and limitations.", kind="primary_research")
    return {
        "sources": [{"url": e["url"], "title": e["title"], "publisher": "Publisher", "used_for": "topic"}
                    for e in evidence],
        "quotation": {"kind": "paraphrase", "source_url": evidence[0]["url"], "source_title": evidence[0]["title"]},
    }, evidence


class SourceEvidenceTests(unittest.TestCase):
    def test_only_real_unique_annotations_are_allowed(self):
        response = search_response()
        evidence = extract_evidence(response)
        self.assertEqual(6, len(evidence))
        self.assertEqual("https://example.org/article/0", evidence[0]["url"])
        self.assertIn("Publisher 0", evidence[0]["summary"])
        response["output"][1]["content"][0]["text"] += "https://invented.example/article"
        self.assertNotIn("invented.example", json.dumps(extract_evidence(response)))
        response["output"][0]["status"] = "failed"
        with self.assertRaises(EvidenceError):
            extract_evidence(response)

    def test_duplicate_or_ambiguous_citations_fail_closed(self):
        response = search_response()
        annotations = response["output"][1]["content"][0]["annotations"]
        for annotation in annotations:
            annotation["url"] = "https://example.org/same#page=1"
        with self.assertRaisesRegex(EvidenceError, "최소 6"):
            extract_evidence(response)
        response = search_response()
        content = response["output"][1]["content"][0]
        content["annotations"] = content["annotations"][:5]
        with self.assertRaises(EvidenceError):
            extract_evidence(response)

    def test_source_binding_blocks_invented_url_title_or_direct_quote(self):
        report, evidence = grounded_report()
        validate_source_bindings(report, evidence)
        for field, value in [("url", "https://example.org/fabricated"), ("title", "False title")]:
            modified = copy.deepcopy(report)
            modified["sources"][1][field] = value
            with self.assertRaises(EvidenceError):
                validate_source_bindings(modified, evidence)
        report["quotation"]["kind"] = "direct_quote"
        with self.assertRaises(EvidenceError):
            validate_source_bindings(report, evidence)

    def test_review_rejects_unsupported_statistic_even_with_real_url(self):
        report, evidence = grounded_report()
        report["sections"] = [{"id": "04", "body": ["Amsterdam waiting time fell 15%."]}]
        with patch.object(generator, "get_openai_client", return_value=Mock()), \
             patch.object(generator, "parse_completed_json", return_value={"passed": False, "issues": ["Unsupported 15%"]}):
            with self.assertRaisesRegex(EvidenceError, "Unsupported 15%"):
                generator.review_report_evidence(report, evidence)
        with patch.object(generator, "get_openai_client", return_value=Mock()), \
             patch.object(generator, "parse_completed_json", return_value={"passed": True, "issues": ["not supported"]}):
            with self.assertRaises(EvidenceError):
                generator.review_report_evidence(report, evidence)

    def test_api_gate_never_publishes_rejected_final_draft(self):
        report, evidence = grounded_report()
        report.update(title="Evidence test", category={}, _retrieved_sources=evidence)
        topic = {"topic": "Evidence test", "main_category": "기술·공학", "mid_category": "검증", "sub_category": "검증"}
        with patch.object(runner, "load_json", return_value={}), \
             patch.object(runner, "select_topic", return_value=topic), \
             patch.object(runner, "validate_report_structure"), \
             patch.object(runner, "normalize_table_rows", side_effect=lambda r: r), \
             patch.object(generator, "generate_report", return_value=report), \
             patch.object(generator, "review_report_evidence", side_effect=EvidenceError("Unsupported statistic")) as review, \
             patch.object(runner, "save_render_publish_report") as publish, \
             patch.dict(os.environ, {"REPORT_DATE": "", "REPORT_SKIP_EXISTING_DATE": "0", "REPORT_VALIDATION_RETRIES": "0"}):
            with self.assertRaisesRegex(EvidenceError, "Unsupported statistic"):
                runner.run_api()
        review.assert_called_once()
        publish.assert_not_called()


if __name__ == "__main__":
    unittest.main()
