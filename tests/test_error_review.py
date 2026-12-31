import json,os,sys,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
from report_pipeline.error_review import checkpoint,finalize_review
from public_operation_history import quality,artifact_ref
from summarize_source_observation import summarize

class ErrorReviewTests(unittest.TestCase):
    def test_reader_only_snapshot_latest_and_failure_banner(self):
        r={"title":"건축 <script>alert(1)</script>","subtitle":"첫 초안","date":"2026-12-31",
           "sections":[{"id":"01","label":"01","title":"개념","body":["본문 sk-proj-abcdefghijklmnopqrstuvwxyz"],"source_keys":["source_1"]}],
           "term_box":{"title":"용어","items":[{"term":"Test","description":"원문에 없는 수치 100%."}]},
           "sources":[{"title":"공개 자료","url":"https://example.org/report"},{"title":"제한 URL","url":"https://example.org/?auth=SECRET"}],
           "_retrieved_sources":[{"document_text":"PRIVATE ORIGINAL"}],
           "presentation_glossary":[{"source_key":"secret_route"}],"claim_citations":{"raw": "private"}}
        with tempfile.TemporaryDirectory() as d,patch.dict(os.environ,{"REPORT_ERROR_REVIEW_DIR":d}):
            checkpoint(r,"writing")
            r["subtitle"]="최종 수정 초안"
            checkpoint(r,"claim_repair")
            operation={"status":"failed","run_id":"42","selected_date":"2026-12-31","failure_stage":"review","reason_code":"claim_numeric_mismatch","failure_field":"term.0.0","api_usage":{"totals":{"total_tokens":342624}}}
            self.assertTrue(finalize_review(d,operation))
            html=(Path(d)/"error-review.html").read_text()
            for v in ("오류 리포트","최종 수정 초안","claim_numeric_mismatch","term.0.0","342624","원문에 없는 수치","https://example.org/report","&lt;script&gt;"):
                self.assertIn(v,html)
            for v in ("첫 초안","<script>","sk-proj-","PRIVATE ORIGINAL","secret_route","auth=SECRET"):
                self.assertNotIn(v,html)
            self.assertFalse(finalize_review(d,{"status":"generated"}))
    def test_no_draft_and_no_fabrication(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertFalse(finalize_review(d,{"status":"failed","reason_code":"source_gate_missing_count"}))
            self.assertIn("초안 미생성 또는 보존되지 않음",(Path(d)/"error-review.html").read_text())
    def test_language_diversity_is_independent_of_quality(self):
        q={"mode":"observation_v1","result":"PASS_WITH_WARNINGS","strict_result":"PASS",
           "warnings":[{"code":"source_language_group_missing","stage":"collection","action":"continue"}],
           "metrics":{"language_diversity":{"korean":3,"foreign":0,"unknown":0}}}
        result=quality(q)
        self.assertEqual(result["result"],"PASS")
        self.assertEqual(result["warning_codes"],[])
        self.assertEqual(result["language_diversity"]["foreign"],0)
        row={"kind":"generation","run_id":"42","status":"staged","selected_date":"2026-12-31","source_quality":q}
        kpi=summarize([],[],[row],"2026-12-31","2026-12-31")
        self.assertEqual(kpi["warning_matrix"],[])
        self.assertEqual(kpi["blocked_matrix"],[])
        self.assertEqual(kpi["language_diversity"]["foreign_selected"],0)
    def test_artifact_ref_only_exact_name(self):
        records=[{"name":"journal-error-review-42-2","id":123},{"name":"journal-error-review-42-1","id":456,"expired":True},{"name":"journal-error-review-42-1","id":789,"expired":False}]
        self.assertEqual(artifact_ref(records,"journal-error-review-42-1")["id"],"789")
        self.assertIsNone(artifact_ref(records,"journal-error-review-43-1"))

if __name__=="__main__":unittest.main()
