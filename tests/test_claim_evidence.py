import copy
import json
from pathlib import Path
import tempfile
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from report_pipeline.claim_evidence import (
    EvidenceError, collect_units, validate_claim_batch, citation_groups, verify_claim_coverage,
)
from report_pipeline.publication_gate import METHOD, file_sha256, verify_bundle
from report_pipeline.source_documents import extract_document, select_document_text, crossref_record_status, GAP
import run_daily_report as runner

ORIGINAL = "The researchers observed a 12% increase in movement during the field experiment; causation was not established."
DOCS = [{"url": f"https://example.org/paper/{i}", "title": f"Paper {i}", "publisher": "Journal",
         "kind": "primary_research", "document_text": ORIGINAL, "document_sha256": "a"*64, "retrieved_at": "2026-12-28T00:00:00Z",
         "review_anchors": [{"field": "04", "passage_sha256": "b"*64}], "doi_check": {"status": "no_doi_found"}}
        for i in range(6)]


class ClaimTests(unittest.TestCase):
    def unit(self, text="이 연구에서는 이동량이 12% 늘었다."):
        return {"id": "section.04.0.0", "group": "section.04.0", "text": text,
                "source_keys": ["source_1"], "context": "실험"}

    def verdict(self, unit):
        return {"claims": [{"id": unit["id"], "kind": "fact", "supported": True, "issue": "",
                            "anchors": [{"source_key": "source_1", "assertion": unit["text"], "passage": ORIGINAL}]}]}

    def test_wrong_number_or_source_or_missing_unit_rejected(self):
        unit = self.unit()
        validate_claim_batch([unit], DOCS, self.verdict(unit))
        wrong = self.unit("이 연구에서는 이동량이 15% 늘었다.")
        with self.assertRaisesRegex(EvidenceError, "수치"):
            validate_claim_batch([wrong], DOCS, self.verdict(wrong))
        result = self.verdict(unit)
        result["claims"][0]["anchors"][0]["source_key"] = "source_2"
        with self.assertRaises(EvidenceError):
            validate_claim_batch([unit], DOCS, result)
        with self.assertRaises(EvidenceError):
            validate_claim_batch([unit], DOCS, {"claims": []})

    def test_nonclaim_cannot_hide_unsupported_assertion(self):
        unit = self.unit("코끼리의 이동은 지도자의 GPS 추적으로 확인되었다.")
        verdict = self.verdict(unit)
        verdict["claims"][0].update(kind="nonclaim", anchors=[])
        with self.assertRaises(EvidenceError):
            validate_claim_batch([unit], DOCS, verdict)

    def test_hidden_html_and_retracted_documents(self):
        page = ("<html><body><div hidden><div>BAD</div>STILL_BAD</div>"
                "<article>" + ORIGINAL * 4 + "</article></body></html>").encode()
        _, text = extract_document(page, "text/html")
        self.assertNotIn("BAD", text)
        with self.assertRaisesRegex(EvidenceError, "retracted"):
            extract_document(("<html><body>This article has been retracted. " + ORIGINAL*4 + "</body></html>").encode(), "text/html")
        long_text = ("Introductory background. " * 1600) + " Results " + ORIGINAL*20 + " End"
        selected = select_document_text(long_text)
        self.assertIn(ORIGINAL, selected)
        self.assertIn(GAP, selected)

    def test_crossref_retraction_and_correction_gate(self):
        record = {"status": "ok", "message": {"DOI": "10.1234/test", "title": ["Study"]}}
        self.assertEqual("crossref_no_linked_adverse_update",
                         crossref_record_status(record, "10.1234/test")["status"])
        for kind in ("retraction", "correction", "expression-of-concern"):
            record["message"]["updated-by"] = [{"type": kind}]
            with self.assertRaises(EvidenceError):
                crossref_record_status(record, "10.1234/test")
        with self.assertRaises(EvidenceError):
            crossref_record_status(record, "10.1234/wrong")

    def test_bundle_gate_fails_if_claims_or_artifacts_changed(self):
        report = {"title": "연구", "sections": [{"id": "04", "title": "사례", "source_keys": ["source_1"],
                   "body": ["이 연구에서는 이동량이 12% 늘었다."]}],
                  "quotation": {"kind": "paraphrase", "quote": "Movement increased by 12%.",
                                "source_title": DOCS[0]["title"], "source_url": DOCS[0]["url"]},
                  "sources": [{k: d[k] for k in ("url", "title", "publisher")} for d in DOCS]}
        units = collect_units(report)
        audit = []
        for unit in units:
            result = self.verdict(unit)
            audit.extend(validate_claim_batch([unit], DOCS, result))
        report["claim_citations"] = citation_groups(units, audit)
        verify_claim_coverage(report, audit)
        with tempfile.TemporaryDirectory() as temp:
            prefix = Path(temp)/"test"
            files = [Path(str(prefix)+"_Report."+ext) for ext in ("json", "html", "pdf")]
            files[0].write_text(json.dumps(report), encoding="utf-8")
            files[1].write_text('<a href="#source-1">[1]</a><div id="source-1"></div>', encoding="utf-8")
            files[2].write_bytes(b"PDF fixture")
            manifest = {"method": METHOD, "review": "passed", "claims": audit, "sources": DOCS,
                        "artifact_sha256": {f.name: file_sha256(f) for f in files}}
            evidence_file = Path(str(prefix)+"_Evidence.json")
            evidence_file.write_text(json.dumps(manifest), encoding="utf-8")
            verify_bundle(prefix)
            manifest["sources"] = copy.deepcopy(DOCS)
            manifest["sources"][0]["kind"] = "editorial_report"
            evidence_file.write_text(json.dumps(manifest), encoding="utf-8")
            with self.assertRaisesRegex(EvidenceError, "case study has no direct"):
                verify_bundle(prefix)
            # Current case-policy manifest can admit independent secondary case
            # sources but not source type alone or a missing second anchor.
            b_sources = copy.deepcopy(DOCS)
            b_report = copy.deepcopy(report)
            b_report["sections"][0]["source_keys"] = ["source_1", "source_2"]
            for i, source in enumerate(b_sources):
                source["case_evidence"] = {"role":"context","name":"","origin":""}
                if i < 2:
                    source.update(kind="editorial_report", publisher=f"Publisher {i}",
                                  url=f"https://publisher{i}.org/case", document_sha256=str(i+1)*64,
                                  case_evidence={"role":"secondary","name":"Named case","origin":f"Origin {i}"})
                    b_report["sources"][i].update(url=source["url"],publisher=source["publisher"])
            b_report["quotation"]["source_url"] = b_sources[0]["url"]
            b_units = collect_units(b_report)
            b_audit = []
            for unit in b_units:
                b_audit.extend(validate_claim_batch([unit], b_sources, self.verdict(unit)))
            b_report["claim_citations"] = citation_groups(b_units,b_audit)
            files[0].write_text(json.dumps(b_report), encoding="utf-8")
            b_manifest = {**manifest,"case_evidence_version":1,"claims":b_audit,"sources":b_sources,
                          "artifact_sha256":{f.name:file_sha256(f) for f in files}}
            evidence_file.write_text(json.dumps(b_manifest),encoding="utf-8")
            verify_bundle(prefix, require_case_policy=True)
            from report_pipeline.document_identity import make_record
            with self.assertRaisesRegex(EvidenceError,"missing current publisher identity"):
                verify_bundle(prefix, require_case_policy=True, require_identity_policy=True)
            b_manifest["identity_evidence_version"]=1
            for source in b_sources:
                source["publisher_identity"]=make_record(source["publisher"],"publisher","explicit_publisher")
                source["source_origins"]=[]
            evidence_file.write_text(json.dumps(b_manifest),encoding="utf-8")
            verify_bundle(prefix,require_case_policy=True,require_identity_policy=True)
            saved=b_sources[0]["publisher_identity"]
            b_sources[0]["publisher_identity"]=make_record("Invented publisher","publisher","explicit_publisher")
            evidence_file.write_text(json.dumps(b_manifest),encoding="utf-8")
            with self.assertRaisesRegex(EvidenceError,"invalid publisher identity"):
                verify_bundle(prefix,require_case_policy=True,require_identity_policy=True)
            b_sources[0]["publisher_identity"]=saved
            b_sources[1]["case_evidence"]["origin"] = b_sources[0]["case_evidence"]["origin"]
            evidence_file.write_text(json.dumps(b_manifest),encoding="utf-8")
            with self.assertRaisesRegex(EvidenceError,"independent corroboration"):
                verify_bundle(prefix, require_case_policy=True)
            # Provisional case-only bypass is opt-in, hash-bound, and never normal publication.
            b_report["status"]="provisional_case_review_pending"
            b_manifest["provisional_case_review_pending"]=True
            files[0].write_text(json.dumps(b_report),encoding="utf-8")
            b_manifest["artifact_sha256"]={f.name:file_sha256(f) for f in files}
            evidence_file.write_text(json.dumps(b_manifest),encoding="utf-8")
            with self.assertRaisesRegex(EvidenceError,"must never enter normal publication"):
                verify_bundle(prefix,require_case_policy=True,require_identity_policy=True)
            verify_bundle(prefix,require_case_policy=True,require_identity_policy=True,allow_provisional=True)
            files[0].write_text(json.dumps(report), encoding="utf-8")
            manifest["sources"] = DOCS
            evidence_file.write_text(json.dumps(manifest), encoding="utf-8")
            files[1].write_text("tampered", encoding="utf-8")
            with self.assertRaisesRegex(EvidenceError, "hash mismatch"):
                verify_bundle(prefix)
            manifest["artifact_sha256"][files[1].name] = file_sha256(files[1])
            manifest["claims"] = audit[1:]
            evidence_file.write_text(json.dumps(manifest), encoding="utf-8")
            with self.assertRaises(EvidenceError):
                verify_bundle(prefix)

    def test_compact_citations_and_html_escape(self):
        fixture = Path(__file__).resolve().parents[1] / "outputs/20261228_animal_behavioral_ecolog_Report.json"
        report = json.loads(fixture.read_text(encoding="utf-8"))
        report["claim_citations"] = {"section.01.0": [1], "table.table_1.0": [2]}
        report["sections"][0]["body"][0] = '<script>not executable</script>'
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp)/"render.html"
            runner.render_html(report, path)
            html = path.read_text(encoding="utf-8")
        self.assertIn('&lt;script&gt;not executable&lt;/script&gt;', html)
        self.assertNotIn('<script>not executable</script>', html)
        self.assertIn('class="claim-citations"', html)
        self.assertIn('href="#source-1"', html)
        self.assertIn('href="#source-2"', html)
        self.assertNotIn('class="section-citations"', html)


if __name__ == "__main__":
    unittest.main()
