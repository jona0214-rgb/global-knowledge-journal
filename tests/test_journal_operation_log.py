import json,os,sys,tempfile,unittest
from datetime import datetime,timezone
from pathlib import Path
from unittest.mock import patch,Mock
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
import run_daily_report as runner
import generate_report as gen
import record_publication as pub
from report_pipeline.operation_log import OperationLog,finalize,audit_day,new_record
from report_pipeline.passage_index import UnsupportedEvidenceError

D="2026-12-30"
def row(d,category="자연·환경·지리"):
    return {"date":d,"status":"published_api","title":"topic "+d,"main_category":category}

class JournalOperationTests(unittest.TestCase):
    def test_daily_and_recovery_slots_are_disjoint(self):
        self.assertEqual(D,runner.select_scheduled_report_date(D,[row("2026-12-28")],3,"daily"))
        self.assertEqual("2026-12-27",runner.select_scheduled_report_date(D,[row(D),row("2026-12-28")],3,"recovery"))
        self.assertIsNone(runner.select_scheduled_report_date(D,[row(D)],3,"daily"))
        self.assertIsNone(runner.select_scheduled_report_date(D,[row("2026-12-27"),row("2026-12-28"),row("2026-12-29")],3,"recovery"))
        self.assertEqual("2026-12-29",runner.select_scheduled_report_date(D,[row("2026-12-27"),row("2026-12-28"),{"date":"2026-12-29","status":"published_mock"}],3,"recovery"))

    def test_rotation_stable_with_future_staged_date_and_backfill(self):
        taxonomy=runner.load_topic_taxonomy()
        order=taxonomy["category_order"]
        anchor=row("2026-12-28",order[7])
        daily=runner.get_rotation_target({},taxonomy,[anchor],D)
        self.assertEqual(order[9],daily)
        self.assertEqual(order[8],runner.get_rotation_target({},taxonomy,[anchor,row(D,daily)],"2026-12-29"))
        self.assertEqual(order[0],runner.get_rotation_target({},taxonomy,[anchor,row(D,daily)],"2026-12-31"))

    def test_exact_python_decision_and_no_raw_model_message(self):
        with tempfile.TemporaryDirectory() as tmp:
            op=OperationLog(Path(tmp)/"attempt.json","generation")
            op.select(D,{"topic":"Wetland","main_category":"Nature"})
            op.fail(UnsupportedEvidenceError("raw untrusted text",code="wrong_source",field="04",source_key="source_2"),"review",{"totals":{"total_tokens":500}})
            data=json.loads(op.path.read_text())
            self.assertEqual("wrong_source",data["reason_code"])
            self.assertEqual("04",data["failure_field"])
            self.assertEqual("source_2",data["failure_source"])
            self.assertEqual("python_exception",data["decision_time_basis"])
            self.assertTrue(data["decision_at_utc"] and data["decision_at_kst"])
            self.assertNotIn("raw untrusted text",json.dumps(data))
            done=finalize(data,"failure",{"generate":"failure"},{})
            self.assertEqual(data["decision_at_utc"],done["decision_at_utc"])

    def test_setup_or_publication_failure_time_not_fabricated(self):
        data=new_record("publication",{})
        done=finalize(data,"failure",{"missing_staged":"failure"},{},step_times={"missing_staged":"2026-12-29T23:15:00Z"})
        self.assertEqual("missing_staged_failure",done["reason_code"])
        self.assertEqual("actions_step_completed",done["decision_time_basis"])
        self.assertEqual("2026-12-30T08:15:00+09:00",done["decision_at_kst"])
        unknown=finalize(data,"cancelled",{}, {})
        self.assertIsNone(unknown["decision_at_utc"])
        self.assertEqual("not_observed",unknown["decision_time_basis"])
        self.assertTrue(unknown["observed_at_utc"])

    def test_missing_and_late_daily_audit_does_not_invent_failure_cause(self):
        day="2026-12-29"
        missing=audit_day(day,[],[],[],[],checked_at="2026-12-29T15:20:00Z")
        self.assertEqual("missing",missing["generation_status"])
        self.assertEqual("missing",missing["publication_status"])
        self.assertEqual("generation_not_complete_by_cutoff",missing["reason_code"])
        hist={**row(day),"catalog_updated_at":"2026-12-29T14:50:00Z","publication_pushed_at":"2026-12-29T15:02:00Z"}
        late=audit_day(day,[row(day)],[row(day)],[hist],[hist])
        self.assertEqual("on_time",late["generation_status"])
        self.assertEqual("late",late["publication_status"])
        self.assertEqual("not_proven_by_catalog_alone",late["pages_visibility_at_cutoff"])
        verified={**hist,"publication_pushed_at":"2026-12-29T14:51:00Z"}
        observed={"selected_dates":[day],"pages_verified_dates":{day:"2026-12-29T14:55:00Z"},"status":"published_verified"}
        complete=audit_day(day,[row(day)],[],[verified],[],attempts=[observed])
        self.assertEqual("verified_on_time",complete["publication_status"])
        self.assertEqual("deadline_met",complete["reason_code"])

    def test_publish_multiple_new_dates_without_rewriting_old_metadata(self):
        old=row("2026-12-28")
        dates=pub.new_report_dates([old],[old,row("2026-12-29"),row(D)])
        self.assertEqual(["2026-12-29",D],dates)
        with tempfile.TemporaryDirectory() as tmp:
            t=Path(tmp);reports=t/"reports.json";history=t/"history.json";latest=t/"latest.json";status=t/"status.json"
            reports.write_text(json.dumps([old,row("2026-12-29"),row(D)]))
            latest.write_text(json.dumps(row(D)))
            history.write_text(json.dumps([{**old,"publication_pushed_at":"unchanged"},row("2026-12-29"),row(D)]))
            with patch.object(pub,"REPORTS_PATH",reports),patch.object(pub,"LATEST_PATH",latest),patch.object(pub,"HISTORY_PATH",history),patch.object(pub,"STATUS_PATH",status):
                self.assertEqual(dates,pub.record_publications(datetime(2026,12,29,23,tzinfo=timezone.utc),dates))
            entries={x["date"]:x for x in json.loads(history.read_text())}
            self.assertEqual("unchanged",entries["2026-12-28"]["publication_pushed_at"])
            for d in dates:self.assertIn("publication_pushed_at",entries[d])
            self.assertEqual(D,json.loads(status.read_text())["date"])

    def test_run_api_no_backlog_does_not_call_generator(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/"attempt.json"
            env={"REPORT_SCHEDULE_SLOT":"recovery","REPORT_SLOT_DATE":D,"REPORT_DATE":"",
                 "REPORT_SKIP_EXISTING_DATE":"1","REPORT_RECOVER_MISSING_DAYS":"3","REPORT_OPERATION_LOG_PATH":str(path)}
            with patch.dict(os.environ,env),patch.object(runner,"get_today_kst",return_value=D),patch.object(runner,"load_json",return_value=[row("2026-12-27"),row("2026-12-28"),row("2026-12-29")]),patch.object(gen,"generate_report") as generator:
                runner.run_api()
            generator.assert_not_called()
            data=json.loads(path.read_text())
            self.assertEqual("skipped",data["status"])
            self.assertEqual("no_recovery_backlog",data["reason_code"])

    def test_generation_exception_records_actual_selected_date_and_stage(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/"attempt.json"
            env={"REPORT_SCHEDULE_SLOT":"daily","REPORT_SLOT_DATE":D,"REPORT_DATE":"",
                 "REPORT_SKIP_EXISTING_DATE":"1","REPORT_RECOVER_MISSING_DAYS":"3","REPORT_OPERATION_LOG_PATH":str(path),
                 "REPORT_SOURCE_RECOVERY_DIR":"","REPORT_VALIDATION_RETRIES":"0"}
            topic={"topic":"Wetlands","main_category":"Nature"}
            error=UnsupportedEvidenceError("untrusted detail",code="wrong_source",field="04")
            with patch.dict(os.environ,env),patch.object(runner,"get_today_kst",return_value=D),patch.object(runner,"load_json",return_value=[]),patch.object(runner,"select_topic",return_value=topic),patch.object(gen,"generate_report",side_effect=error):
                with self.assertRaises(UnsupportedEvidenceError):
                    runner.run_api()
            data=json.loads(path.read_text())
            self.assertEqual(D,data["selected_date"])
            self.assertEqual("failed",data["status"])
            self.assertEqual("wrong_source",data["reason_code"])
            self.assertTrue(data["decision_at_utc"])

    def test_planning_failure_distinguished_from_source_collection_without_recovery(self):
        from report_pipeline.source_evidence import EvidenceError
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/"attempt.json"
            env={"REPORT_SCHEDULE_SLOT":"daily","REPORT_SLOT_DATE":D,"REPORT_DATE":"",
                 "REPORT_SKIP_EXISTING_DATE":"1","REPORT_RECOVER_MISSING_DAYS":"3","REPORT_OPERATION_LOG_PATH":str(path),
                 "REPORT_SOURCE_RECOVERY_DIR":"","REPORT_VALIDATION_RETRIES":"0"}
            topic={"topic":"Wetlands","main_category":"Nature"}
            for code,phase in (("source_gate_missing_count","source_pending"),
                               ("plan_source_linkage_insufficient","evidence_plan"),
                               ("plan_source_usage_not_suitable","evidence_plan")):
                with self.subTest(code=code):
                    path.unlink(missing_ok=True)
                    err=EvidenceError("private")
                    err.code=code
                    if phase=="evidence_plan":err.operation_phase=phase
                    with patch.dict(os.environ,env),patch.object(runner,"get_today_kst",return_value=D),patch.object(runner,"load_json",return_value=[]),patch.object(runner,"select_topic",return_value=topic),patch.object(gen,"generate_report",side_effect=err):
                        with self.assertRaises(EvidenceError):runner.run_api()
                    data=json.loads(path.read_text())
                    self.assertEqual(phase,data["failure_stage"])
                    self.assertEqual(code,data["reason_code"])
                    self.assertNotIn("private",json.dumps(data))
                    self.assertTrue(data["decision_at_utc"])

    def test_both_expected_assets_must_be_visible(self):
        import verify_published_site as verifier
        expected={**row(D),"report_id":"r1","html_url":"outputs/a.html","pdf_url":"outputs/a.pdf"}
        with patch.object(verifier,"fetch_json",return_value=[expected]),patch.object(verifier,"asset_is_visible",side_effect=[True,False]) as asset:
            self.assertFalse(verifier.verify_once("https://example.test/",D,expected))
            self.assertEqual(2,asset.call_count)
        with patch.object(verifier,"fetch_json",return_value=[{**expected,"report_id":"different"}]),patch.object(verifier,"asset_is_visible") as asset:
            self.assertFalse(verifier.verify_once("https://example.test/",D,expected))
            asset.assert_not_called()

if __name__=="__main__":unittest.main()
