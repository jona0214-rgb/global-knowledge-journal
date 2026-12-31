import hashlib,io,json,sys,unittest,zipfile
from pathlib import Path
from unittest.mock import Mock
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))

from public_operation_history import summarize,decode_artifact,merge_history,fetch_record,REPO

def record():
    return {"schema_version":1,"kind":"generation","run_id":"52913527291","run_attempt":"1","status":"failed",
            "event":"workflow_dispatch","selected_date":"2026-12-31","scheduled_date":"2026-12-31",
            "selected_dates":["2026-12-31"],"topic":"지속가능한 공간 설계","category":"예술·디자인",
            "reason":"RAW API RESPONSE PRIVATE TEXT","failure_stage":"review","reason_code":"claim_numeric_mismatch",
            "failure_field":"term.2.1","decision_at_utc":"2026-12-31T06:17:22Z","decision_time_basis":"python_exception",
            "started_at_utc":"2026-12-31T06:08:40Z","api_usage":{"totals":{"total_tokens":342624,"requests":27,"input_tokens":326722,"output_tokens":15902,"api_key":"secret","complete_response_usage":True},"stages":{"writing":{"total_tokens":49008,"requests":1},"raw_model_output":{"total_tokens":999}}},
            "source_quality":{"mode":"observation_v1","result":"PASS_WITH_WARNINGS","strict_result":"FAIL","warnings":[{"code":"source_count_below_six","detail":"secret body"}]},
            "raw_document":"private","failure_issues":[{"detail":"raw source URL"}]}
def archive(data):
    buf=io.BytesIO()
    with zipfile.ZipFile(buf,"w") as z:z.writestr("attempt.json",json.dumps(data))
    return buf.getvalue()
class PublicOperationTests(unittest.TestCase):
    def test_public_fields_are_allowlisted(self):
        x=summarize(record(),"52913527291",1,324)
        self.assertEqual(x["api_usage"]["totals"]["total_tokens"],342624)
        self.assertEqual(x["reason"],"수치·비율이 연결 원문에서 확인되지 않음")
        self.assertEqual(x["decision_at_utc"],"2026-12-31T06:17:22+00:00")
        self.assertEqual(x["source_quality"]["warning_codes"],["source_count_below_six"])
        serialized=json.dumps(x)
        for word in ("RAW","PRIVATE","secret","raw_document","raw_model_output","failure_issues","api_key"):
            self.assertNotIn(word,serialized)
    def test_missing_decision_and_usage_are_unknown_not_zero(self):
        r=record();r.pop("api_usage");r["decision_time_basis"]="not_observed";r["selected_date"]=None;r["topic"]="https://fake.com/?token=hidden"
        q=summarize(r,r["run_id"])
        self.assertIsNone(q["api_usage"]);self.assertIsNone(q["decision_at_utc"]);self.assertIsNone(q["selected_date"]);self.assertEqual(q["topic"],"")
    def test_digest_exact_and_trusted_run(self):
        r=record();raw=archive(r);digest="sha256:"+hashlib.sha256(raw).hexdigest()
        with self.assertRaises(ValueError):decode_artifact(raw,"sha256:"+"0"*64)
        run={"id":52913527291,"status":"completed","conclusion":"failure","head_branch":"main","head_repository":{"full_name":REPO},"path":".github/workflows/daily-report.yml","event":"workflow_dispatch","run_attempt":1,"run_number":324}
        client=Mock();client.get.side_effect=[run,{"artifacts":[{"id":12,"name":"journal-operation-generation-52913527291-1","size_in_bytes":len(raw),"digest":digest}]}];client.download.return_value=raw
        x=fetch_record(client,52913527291);self.assertEqual(x["origin"],"operation_artifact");self.assertEqual(x["api_usage"]["totals"]["total_tokens"],342624)
        fork={**run,"head_repository":{"full_name":"fork/repo"}}
        client.get.side_effect=[fork]
        with self.assertRaises(ValueError):fetch_record(client,52913527291)
    def test_dedup_run_attempt_and_precedence(self):
        trusted=summarize(record(),"52913527291",1,324)
        degraded={**trusted,"origin":"actions_metadata","api_usage":None}
        second={**degraded,"run_attempt":"2"}
        x=merge_history([trusted],[degraded,second])
        self.assertEqual(len(x),2)
        self.assertIsNotNone(next(r for r in x if r["run_attempt"]=="1")["api_usage"])
    def test_seed_history_actual_run_and_legacy_labels(self):
        rows=json.loads((Path(__file__).resolve().parents[1]/"public/operation-history.json").read_text())
        latest=next(r for r in rows if r["run_id"]=="52913527291")
        self.assertEqual(latest["api_usage"]["totals"]["total_tokens"],342624)
        self.assertEqual(latest["status"],"failed")
        self.assertEqual(latest["failure_field"],"term.2.1")
        self.assertTrue(any(r["origin"]=="actions_log" and r["decision_time_basis"]=="log_error_observed" for r in rows))
