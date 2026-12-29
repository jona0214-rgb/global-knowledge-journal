from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from report_pipeline.api_usage import UsageLedger
import generate_report as generator


def response(id, inp, out, status="completed", searches=0):
    return {"id": id, "status": status, "model": "test-model",
            "usage": {"input_tokens": inp, "output_tokens": out, "total_tokens": inp+out,
                      "input_tokens_details": {"cached_tokens": inp//2},
                      "output_tokens_details": {"reasoning_tokens": out//2}},
            "output": [{"type": "web_search_call"} for _ in range(searches)]}


class UsageTests(unittest.TestCase):
    def test_all_stages_retries_and_duplicate_response(self):
        ledger = UsageLedger()
        ledger.response("리포트 웹 검색 근거 수집", response("r1", 100, 20, searches=3), 1)
        ledger.response("OpenAI 리포트 생성", response("r2", 300, 50, "incomplete"), 2)
        ledger.response("OpenAI 리포트 생성", response("r3", 400, 60), 2)
        ledger.response("OpenAI 리포트 생성", response("r3", 400, 60), 2)
        ledger.response("원문 출처 적합성 검증", response("r4", 200, 30), 1)
        ledger.response("개별 주장 원문 근거 검증", response("r5", 600, 70), 3)
        ledger.error("개별 주장 원문 근거 검증", TimeoutError(), 4)
        s = ledger.summary()
        self.assertEqual(1830, s["totals"]["total_tokens"])
        self.assertEqual(6, s["totals"]["requests"])
        self.assertEqual(1, s["totals"]["failed_requests"])
        self.assertEqual(1, s["totals"]["incomplete_responses"])
        self.assertEqual(3, s["totals"]["web_search_calls"])
        self.assertFalse(s["totals"]["complete_response_usage"])
        self.assertEqual(900, s["new_verification_stages"]["total_tokens"])
        self.assertEqual(810, s["comparable_stages"]["total_tokens"])
        self.assertEqual(87503.2, s["comparison"]["legacy_logged_mean"]["reference_tokens"])
        self.assertEqual(99744, s["comparison"]["legacy_20261228_comparable"]["reference_tokens"])
        kpi = s["comparison"]["source_assessment_input_reference"]
        self.assertEqual(39493, kpi["reference_tokens"])
        self.assertEqual(200, kpi["actual_input_tokens"])
        self.assertEqual(50, kpi["target_reduction_pct"])

    def test_writer_recovery_stage_budget_records_actual_average_and_plan(self):
        ledger = UsageLedger()
        ledger.response("리포트 작성 근거 계획", response("p", 12000, 800), 1)
        ledger.response("OpenAI 리포트 생성", response("w", 42000, 6000), 20)
        ledger.response("Deep Dive 문단 보강", response("r1", 7000, 500), 3)
        ledger.response("Deep Dive 문단 보강", response("r2", 9000, 500), 3)
        summary = ledger.summary()
        kpi = summary["comparison"]["writer_recovery_reference"]
        self.assertEqual(42000, kpi["stages"]["writing"]["actual_input_per_response"])
        self.assertEqual(45000, kpi["stages"]["writing"]["target_input_per_response"])
        self.assertEqual(8000, kpi["stages"]["repair"]["actual_input_per_response"])
        self.assertEqual(643980, kpi["failed_run_total"]["reference_tokens"])
        self.assertEqual(12800, summary["new_verification_stages"]["total_tokens"])

    def test_unmetered_response_not_zero_usage_claim(self):
        ledger = UsageLedger()
        ledger.response("OpenAI 주제 후보 생성", {"id": "missing", "status": "completed"}, 1)
        s = ledger.summary()
        self.assertEqual(1, s["totals"]["unmetered_responses"])
        self.assertFalse(s["totals"]["complete_response_usage"])
        ledger.reset()
        self.assertEqual(0, ledger.summary()["totals"]["requests"])

    def test_wrapper_counts_search_without_json_parsing(self):
        ledger = UsageLedger()
        with patch.object(generator, "LEDGER", ledger):
            result = generator.call_openai_with_transient_retries(
                lambda: response("research", 200, 25, searches=2), "리포트 웹 검색 근거 수집")
        self.assertEqual("research", result["id"])
        self.assertEqual(225, ledger.summary()["stages"]["research"]["total_tokens"])


if __name__ == "__main__":
    unittest.main()
