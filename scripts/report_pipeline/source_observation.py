"""Run-scoped quality telemetry; never grants factual or integrity approval."""
from contextvars import ContextVar
from dataclasses import dataclass, field
import json
import re
import os

MODE = "observation_v1"
NOTICE = "출처 품질 관찰 중: 일부 출처 확보·활용 기준이 미충족되었습니다. 확인된 자료 범위에서 작성했습니다."
CASE_NOTICE = "직접 사례 근거 미확보: 이 절은 확인된 원문에 근거한 개념·적용 범위의 설명입니다."
UNUSED_NOTE = "본문 미사용 참고 자료"
CASE_OMITTED_NOTICE = "직접 사례 근거 미확보: 실제 사례 분석을 생략합니다."
CASE_OMISSION_SECTION = {"id":"04","label":"04 / CASE STUDY","title":"직접 사례 확인 보류",
                         "body":["이 리포트는 실제 사례를 입증할 원문을 확보하지 못해 구체적인 사례 분석을 생략합니다."],
                         "source_keys":[]}

def case_omitted(report, section=None):
    q=report.get("source_quality",{})
    if not isinstance(q,dict) or q.get("mode")!=MODE or not any(w.get("code")=="case_omitted" for w in q.get("warnings",[]) if isinstance(w,dict)):
        return False
    section=section if section is not None else next((s for s in report.get("sections",[]) if s.get("id")=="04"),None)
    return section==CASE_OMISSION_SECTION

def omit_case(report):
    if not enabled():raise ValueError("case omission requires observation run")
    import copy
    slot=next(i for i,s in enumerate(report["sections"]) if s.get("id")=="04")
    warn("case_omitted","writing",field="04",action="omit_unverified_case")
    report["sections"][slot]=copy.deepcopy(CASE_OMISSION_SECTION)
    report["source_quality"]=active().snapshot()
    return report
SAFE = re.compile(r"^[A-Za-z0-9_.-]{1,100}$")
WARNING_CODES = {
    "source_count_below_six", "direct_case_missing", "source_language_group_missing",
    "plan_coverage_below_target", "plan_required_field_missing", "plan_source_coverage",
    "source_usage_plan_missing", "draft_source_unused", "case_binding_missing",
    "source_gate_zero_qualified", "alternate_topic_selected", "case_omitted",
}

def label(value):
    return value if isinstance(value, str) and SAFE.fullmatch(value) else "other"

@dataclass
class Observation:
    warnings: list = field(default_factory=list)
    metrics: dict = field(default_factory=dict)
    diagnostics: list = field(default_factory=list)
    previous_topics: list = field(default_factory=list)

    def warn(self, code, stage, *, field="", source_key="", action="continue_with_verified_sources"):
        if code not in WARNING_CODES:
            raise ValueError("unknown observation warning")
        row = {"code":code, "stage":label(stage), "field":label(field) if field else "",
               "source_key":label(source_key) if source_key else "", "action":label(action)}
        if row not in self.warnings:
            self.warnings.append(row)
            print("Source quality warning: "+json.dumps(row,ensure_ascii=False))

    def snapshot(self):
        return {"mode":MODE,"result":"PASS_WITH_WARNINGS" if self.warnings else "PASS",
                "strict_result":"FAIL" if any(w["code"]!="source_language_group_missing" for w in self.warnings) else "PASS",
                "warnings":[dict(w) for w in self.warnings],
                "metrics":dict(self.metrics)}

    def detail(self):
        return {**self.snapshot(), "diagnostics":list(self.diagnostics),"previous_topics":list(self.previous_topics)}

ACTIVE = ContextVar("source_observation", default=None)

def active():
    return ACTIVE.get()

def enabled():
    return active() is not None

def start():
    value=os.getenv("REPORT_SOURCE_QUALITY_MODE","strict")
    if value not in {"strict","observe"}:
        raise ValueError("unknown REPORT_SOURCE_QUALITY_MODE")
    return ACTIVE.set(Observation() if value=="observe" else None)

def warn(code, stage, **kwargs):
    if active(): active().warn(code,stage,**kwargs)

def metrics(stage, **values):
    if active():
        active().metrics[stage]={k:v for k,v in values.items() if type(v) is int or isinstance(v,bool)}

def diagnostic(stage, counts):
    # Fixed reason codes and counts only. No raw source URLs, texts, requests or API responses.
    if active() and isinstance(counts,dict) and len(active().diagnostics)<200:
        active().diagnostics.append({"stage":label(stage),"reasons":{label(k):v for k,v in counts.items() if type(v) is int and v>=0}})

def is_observed_report(report):
    q=report.get("source_quality")
    return isinstance(q,dict) and q.get("mode")==MODE

def validate_summary(report, summary, sources, case_ready):
    """Publication independently checks recorded policy, actual count and case gap."""
    from .source_evidence import EvidenceError
    if summary != report.get("source_quality") or not isinstance(summary,dict) or set(summary)!={"mode","result","strict_result","warnings","metrics"} or summary["mode"]!=MODE:
        raise EvidenceError("observation policy record mismatch")
    warnings=summary["warnings"]
    if not isinstance(warnings,list) or len(warnings)>100 or any(not isinstance(w,dict) or set(w)!={"code","stage","field","source_key","action"} or w["code"] not in WARNING_CODES or any(not isinstance(v,str) or (v and not SAFE.fullmatch(v)) for v in w.values()) for w in warnings):
        raise EvidenceError("invalid observation warning record")
    codes={w["code"] for w in warnings}
    if summary["result"]!=("PASS_WITH_WARNINGS" if warnings else "PASS") or summary["strict_result"]!=("FAIL" if codes-{"source_language_group_missing"} else "PASS"):
        raise EvidenceError("invalid observation verdict")
    if not isinstance(summary["metrics"],dict) or not 1<=len(sources)<=6:
        raise EvidenceError("invalid observation source count")
    usage=summary["metrics"].get("final_usage",{})
    if usage!={"selected":len(sources),"used":sum(bool(s.get("review_anchors")) for s in sources),"case_ready":bool(case_ready)}:
        raise EvidenceError("observation final usage mismatch")
    if len(sources)<6 and "source_count_below_six" not in codes:
        raise EvidenceError("missing original source count warning")
    if "case_omitted" in codes and (case_ready or not case_omitted(report)):
        raise EvidenceError("invalid code-owned omitted case section")
    if not case_ready and not codes.intersection({"direct_case_missing","case_binding_missing","case_omitted"}):
        raise EvidenceError("missing case evidence warning")
    for i,source in enumerate(sources,1):
        if not source.get("review_anchors") and not any(w["code"]=="draft_source_unused" and w["source_key"]==f"source_{i}" for w in warnings):
            raise EvidenceError("missing unused source warning")
    return True
