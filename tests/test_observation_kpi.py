import json,sys,tempfile,unittest,subprocess
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
from summarize_source_observation import summarize

def attempt(rid,kind="generation",status="failed",day="2027-01-02",**extra):
    return {"kind":kind,"run_id":str(rid),"run_attempt":"1","status":status,
            "scheduled_date":day,"selected_date":day,"event":"schedule","slot":"daily",**extra}

def observed():
    return {"mode":"observation_v1","result":"PASS_WITH_WARNINGS","strict_result":"FAIL",
            "metrics":{"collection":{"attempted":10,"eligible":3},"language_diversity":{"korean":3,"foreign":0,"unknown":0}},
            "warnings":[{"code":"source_count_below_six","stage":"collection","action":"continue"}]}

def usage(n,complete=True):
    return {"totals":{"requests":2,"input_tokens":n-1 if n else 0,"output_tokens":1 if n else 0,"total_tokens":n,"complete_response_usage":complete},
            "stages":{"research":{"total_tokens":n}}}

class ObservationKpiTests(unittest.TestCase):
    def test_operation_and_quality_and_cost_have_separate_denominators(self):
        raw=attempt(100,source_quality=observed(),api_usage=usage(20),failure_stage="review",reason_code="claim_numeric_mismatch")
        summary={**raw,"source_quality":{"result":"PASS_WITH_WARNINGS"},"origin":"operation_artifact","api_usage":None}
        attempts=[summary,raw,attempt(101,failure_stage="checkout",reason_code="checkout_failure"),
                  attempt(102,status="timed_out",failure_stage="workflow"),
                  attempt(103,status="cancelled"),
                  attempt(104,kind="publication",failure_stage="publish",reason_code="missing_staged"),
                  attempt(105,status="staged",source_quality=observed(),api_usage=usage(10,False)),
                  attempt(106,status="skipped"),
                  attempt(107,api_usage=usage(0,False)),
                  attempt(999,head_branch="codex/dev"),attempt(998,report_mode="mock")]
        r=summarize([],[],attempts,"2027-01-02","2027-01-02",as_of="2027-01-03")
        op,quality,cost=(r[k] for k in ("operation_kpi","source_quality_kpi","cost_kpi"))
        self.assertEqual(8,op["unique_attempts"])
        self.assertEqual({"failed":4,"timed_out":1,"cancelled":1,"staged":1,"skipped":1},op["outcomes"])
        self.assertEqual(2,quality["coverage"]["detailed_observations"])
        self.assertEqual(6,quality["funnel_attempt_totals"]["eligible"])
        self.assertEqual(2,quality["warning_matrix"][0]["count"])
        self.assertEqual(0,quality["language_diversity"]["foreign_selected"])
        self.assertEqual(2,cost["coverage"]["measured_attempts"])
        self.assertEqual(4,cost["coverage"]["unmeasured_attempts"])
        self.assertEqual(1,cost["coverage"]["skipped_no_api_expected"])
        self.assertEqual(1,cost["coverage"]["partial"])
        self.assertEqual(30,cost["totals_from_measured_attempts"]["total_tokens"])
        self.assertEqual(6,cost["requests_from_all_available_logs"])
        self.assertIn({"kind":"publication","stage":"publish","code":"missing_staged","count":1},op["failure_matrix"])

    def test_backlog_is_counted_on_execution_day_and_target_preserved(self):
        r=attempt(10,day="2027-01-02")
        r.update(slot="recovery",selected_date="2026-12-31")
        x=summarize([],[],[r],"2027-01-02","2027-01-02",as_of="2027-01-03")
        self.assertEqual(1,x["operation_kpi"]["unique_attempts"])
        self.assertEqual({"2026-12-31":1},x["operation_kpi"]["failed_attempt_target_dates"])
        y=summarize([],[],[r],"2026-12-31","2026-12-31",as_of="2027-01-03")
        self.assertEqual(0,y["operation_kpi"]["unique_attempts"])

    def test_deadline_closed_day_and_late_first_verification_distinct(self):
        dates=[f"2027-01-{i:02}" for i in range(1,6)]
        cat=[{"date":day,"status":"published_api"} for day in dates[:4]]
        audits=[
            {"kind":"daily_deadline_audit","report_date":dates[0],"publication_status":"verified_on_time","pages_visible_at_utc":"2027-01-01T06:00:00Z"},
            {"kind":"daily_deadline_audit","report_date":dates[1],"publication_status":"first_verified_late","pages_visible_at_utc":"2027-01-03T00:00:00Z"},
            {"kind":"daily_deadline_audit","report_date":dates[2],"publication_status":"on_time_main_record"},
        ]
        late=attempt(12,"publication","published_verified",day=dates[3],main_push_completed_at_utc="2027-01-05T00:00:00Z")
        r=summarize([],cat,[late],dates[0],dates[-1],daily_audits=audits,as_of=dates[-1])
        op=r["operation_kpi"]
        self.assertEqual(4,op["closed_calendar_days"])
        self.assertEqual([dates[-1]],op["open_or_future_dates"])
        self.assertEqual({"pages_verified_on_time":1,"pages_first_verified_late":1,"main_on_time_pages_unverified":1,"main_pushed_late":1},op["publication_timing"])
        self.assertEqual(25.0,op["verified_on_time_publication_rate_pct"])
        self.assertEqual(25.0,op["verified_late_main_push_rate_pct"])
        self.assertEqual(25.0,op["first_verified_late_rate_pct"])

    def test_manual_pages_verification_and_unknown_attempt_identity(self):
        day="2027-01-02";cat=[{"date":day,"status":"published_api"}]
        known=attempt(89,status="generated",pages_verified_dates={day:"2027-01-02T05:00:00Z"})
        again={**known,"run_attempt":"2","status":"failed"}
        unknown={**known,"run_attempt":None,"status":"failed"}
        r=summarize([],cat,[known,again,unknown],day,day,as_of="2027-01-03")
        self.assertEqual(2,r["operation_kpi"]["unique_attempts"])
        self.assertEqual(1,r["operation_kpi"]["ambiguous_attempt_identity_records"])
        self.assertEqual("pages_verified_on_time",r["operation_kpi"]["publication_timing_by_date"][day])

    def test_real_public_seed_and_cli_arrays(self):
        root=Path(__file__).resolve().parents[1]
        seed=json.loads((root/"public/operation-history.json").read_text())
        verified_ids={"52913527291","52882608543","52863467341","52838036347"}
        sample=[r for r in seed if str(r.get("run_id")) in verified_ids]
        self.assertEqual(4,len(sample))
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/"historical.json";path.write_text(json.dumps(sample))
            r=json.loads(subprocess.check_output([sys.executable,str(root/"scripts/summarize_source_observation.py"),
                      "--start","2026-12-31","--end","2026-12-31","--as-of","2026-12-31",
                      "--history",str(root/"public/generation-history.json"),"--catalog",str(root/"public/reports.json"),
                      "--operation-history",str(path)]))
        self.assertEqual(4,r["operation_kpi"]["unique_attempts"])
        self.assertEqual(4,r["operation_kpi"]["outcomes"]["failed"])
        self.assertEqual(646108,r["cost_kpi"]["totals_from_measured_attempts"]["total_tokens"])
        self.assertEqual(3,r["cost_kpi"]["coverage"]["measured_attempts"])
        self.assertEqual(1,r["source_quality_kpi"]["coverage"]["summary_only"])
        self.assertEqual(3,r["source_quality_kpi"]["language_diversity"]["korean_selected"])
        self.assertEqual(0,r["source_quality_kpi"]["language_diversity"]["foreign_selected"])
        self.assertIsNone(r["operation_kpi"]["verified_on_time_publication_rate_pct"])

if __name__=="__main__":unittest.main()
