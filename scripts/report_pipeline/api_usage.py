"""Measure API response usage across all generation stages and retries."""
from __future__ import annotations

from collections import defaultdict
from pathlib import Path
import json
import time

BASELINE_PATH = Path(__file__).resolve().parents[2] / "config" / "api_usage_baseline.json"
STAGES = {
    "리포트 웹 검색 근거 수집": "research",
    "원문 출처 적합성 검증": "source_assessment",
    "적격 원문 사례 독립 재판정": "case_reassessment",
    "OpenAI 리포트 생성": "writing",
    "리포트 작성 근거 계획": "evidence_plan",
    "출처별 사용 근거 연결": "source_usage_plan",
    "누락 출처 부분 복구": "source_usage_repair",
    "Deep Dive 문단 보강": "repair",
    "인용 부분 복구": "quotation_repair",
    "주장 부분 복구": "claim_repair",
    "출처 근거 독립 검토": "whole_review",
    "개별 주장 원문 근거 검증": "claim_review",
    "최종 고위험 근거 검증": "final_quality_review",
    "원문 수치 보충 판정": "source_measurement_review",
    "OpenAI 주제 후보 생성": "topic_selection",
}
COMPARABLE = {"writing", "repair", "whole_review", "quotation_repair", "claim_repair", "source_usage_repair"}
EXTRA_VERIFICATION = {"source_assessment", "evidence_plan", "claim_review", "case_reassessment", "source_usage_plan", "final_quality_review", "source_measurement_review"}
FIELDS = ("requests", "responses", "failed_requests", "unmetered_responses", "incomplete_responses",
          "input_tokens", "output_tokens", "total_tokens", "cached_input_tokens",
          "reasoning_output_tokens", "web_search_calls", "duration_seconds")


def get_value(obj, key, default=None):
    return obj.get(key, default) if isinstance(obj, dict) else getattr(obj, key, default)


def number(value):
    return value if type(value) is int and value >= 0 else None


def stage_for(operation_name: str) -> str:
    return STAGES.get(operation_name, "other")


class UsageLedger:
    def __init__(self):
        self.reset()

    def reset(self):
        self.entries = []
        self.ids = set()
        self.source_recovery = None

    def response(self, operation_name, response, seconds):
        response_id = get_value(response, "id")
        if isinstance(response_id, str) and response_id:
            if response_id in self.ids:
                return
            self.ids.add(response_id)
        usage = get_value(response, "usage")
        inp = number(get_value(usage, "input_tokens"))
        out = number(get_value(usage, "output_tokens"))
        total = number(get_value(usage, "total_tokens"))
        if total is None and inp is not None and out is not None:
            total = inp + out
        output_items = get_value(response, "output", [])
        if not isinstance(output_items, (list, tuple)):
            output_items = []
        entry = {
            "stage": stage_for(operation_name),
            "model": str(get_value(response, "model", "") or ""),
            "status": str(get_value(response, "status", "") or "unknown"),
            "requests": 1, "responses": 1, "failed_requests": 0,
            "unmetered_responses": int(inp is None or out is None or total is None),
            "incomplete_responses": int(get_value(response, "status") != "completed"),
            "input_tokens": inp or 0, "output_tokens": out or 0, "total_tokens": total or 0,
            "cached_input_tokens": number(get_value(get_value(usage, "input_tokens_details"), "cached_tokens")) or 0,
            "reasoning_output_tokens": number(get_value(get_value(usage, "output_tokens_details"), "reasoning_tokens")) or 0,
            "web_search_calls": sum(get_value(item, "type") == "web_search_call"
                                    for item in output_items),
            "duration_seconds": round(max(0, seconds), 3),
        }
        self.entries.append(entry)
        print("OpenAI usage by stage: " + json.dumps(entry, ensure_ascii=False))

    def error(self, operation_name, error, seconds):
        entry = {key: 0 for key in FIELDS}
        entry.update(stage=stage_for(operation_name), model="", status=type(error).__name__,
                     requests=1, failed_requests=1, duration_seconds=round(max(0, seconds), 3))
        self.entries.append(entry)
        print("OpenAI usage by stage: " + json.dumps(entry, ensure_ascii=False))

    @staticmethod
    def aggregate(entries):
        result = {key: round(sum(e.get(key, 0) for e in entries), 3) for key in FIELDS}
        result["models"] = sorted({e.get("model") for e in entries if e.get("model")})
        result["complete_response_usage"] = bool(entries) and not (
            result["failed_requests"] or result["unmetered_responses"])
        return result

    def summary(self):
        groups = defaultdict(list)
        for entry in self.entries:
            groups[entry["stage"]].append(entry)
        total = self.aggregate(self.entries)
        comparable = self.aggregate([e for e in self.entries if e["stage"] in COMPARABLE])
        extra = self.aggregate([e for e in self.entries if e["stage"] in EXTRA_VERIFICATION])
        baseline = json.loads(BASELINE_PATH.read_text(encoding="utf-8"))
        past = baseline["reports"]
        mean = sum(r["total_tokens"] for r in past) / len(past)
        previous = next(r for r in past if r["date"] == baseline["comparable_date"])
        def compare(actual, reference):
            return {"reference_tokens": reference, "delta_tokens": round(actual-reference, 1),
                    "delta_pct": round(100*(actual/reference-1), 1)} if reference else None
        assessment = self.aggregate(groups.get("source_assessment", []))
        reference = baseline.get("source_assessment_reference", {})
        assessment_kpi = None
        if assessment["responses"] and assessment["complete_response_usage"] and reference.get("input_tokens"):
            assessment_kpi = compare(assessment["input_tokens"], reference["input_tokens"])
            assessment_kpi.update(
                reference_date=reference["date"], reference_assessed_documents=reference["assessed_documents"],
                actual_input_tokens=assessment["input_tokens"], target_reduction_pct=reference["target_reduction_pct"],
                note=reference["note"],
            )
        recovery_reference = baseline.get("writer_recovery_reference", {})
        recovery_kpis = {}
        for stage, ref_tokens, target in (
            ("writing", recovery_reference.get("writing_input_first_request"),
             recovery_reference.get("writing_target_input_per_request")),
            ("repair", (recovery_reference.get("repair_input_total", 0) /
                        max(1, recovery_reference.get("repair_requests", 1))),
             recovery_reference.get("repair_target_input_per_request")),
        ):
            measured = self.aggregate(groups.get(stage, []))
            if ref_tokens and measured["responses"] and measured["complete_response_usage"]:
                average = measured["input_tokens"] / measured["responses"]
                recovery_kpis[stage] = {**compare(average, ref_tokens),
                    "actual_input_per_response": round(average, 1),
                    "responses": measured["responses"], "target_input_per_response": target}
        return {"version": 1, "totals": total, "stages": {key: self.aggregate(v) for key, v in sorted(groups.items())},
                "new_verification_stages": extra, "comparable_stages": comparable,
                "source_recovery": self.source_recovery,
                "comparison": {
                    "legacy_logged_mean": compare(total["total_tokens"], mean) if self.entries else None,
                    "legacy_20261228_comparable": compare(comparable["total_tokens"], previous["total_tokens"])
                    if comparable["requests"] else None,
                    "source_assessment_input_reference": assessment_kpi,
                    "writer_recovery_reference": {
                        "stages": recovery_kpis,
                        "failed_run_total": compare(total["total_tokens"], recovery_reference.get("failed_run_total_tokens"))
                            if self.entries else None,
                        "target_reduction_pct": recovery_reference.get("total_target_reduction_pct"),
                        "note": recovery_reference.get("note"),
                    } if recovery_reference else None,
                    "legacy_dates": [r["date"] for r in past],
                    "legacy_record_incomplete": True,
                    "note": baseline["description"],
                },
                "measurement_note": "Server-returned usage only. Failed requests and SDK-internal retries may be unmetered; tool calls are counted separately, not estimated billing."}


LEDGER = UsageLedger()


def elapsed(start):
    return time.monotonic() - start
