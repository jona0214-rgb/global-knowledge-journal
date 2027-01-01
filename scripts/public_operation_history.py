"""Publish only allowlisted operation metadata, never drafts, source text or secrets.

The operation artifact is authoritative when its digest, exact filename and run
identity match. If a runner could not store it, show the verified Actions outcome
with unknown report date and API usage rather than inventing a record.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import io
import json
import math
import os
from pathlib import Path
import re
import zipfile

from report_pipeline.json_store import load_json, save_json_atomic
from report_pipeline.operation_log import PHASE_REASONS, STEP_REASONS, valid_date
from restore_source_checkpoint import GitHubArtifacts

REPO = "jona0214-rgb/global-knowledge-journal"
WORKFLOWS = {".github/workflows/daily-report.yml": "generation",
             ".github/workflows/publish-report.yml": "publication"}
STATUS = {"failed", "cancelled", "timed_out", "staged", "generated", "generated_local",
          "published_verified", "publication_unverified", "skipped", "workflow_completed", "unknown"}
ID = re.compile(r"^[0-9]{1,20}$")
CODE = re.compile(r"^[A-Za-z0-9_.-]{1,100}$")
DATESTAMP = re.compile(r"^\d{4}-\d{2}-\d{2}T")
PHASES = {
    **PHASE_REASONS, **STEP_REASONS,
    "publication": "게시 실행 실패", "workflow": "워크플로우 종료",
}
REASON_CODES = {
    "claim_numeric_mismatch": "수치·비율이 연결 원문에서 확인되지 않음",
    "source_citation_count_missing": "독립 웹 검색 인용 근거 부족",
    "whole_semantic_rejection": "리포트 주장과 연결 원문의 내용 불일치",
    "claim_unsupported": "해당 주장의 원문 근거 미확인",
    "unsupported_claim": "해당 주장의 원문 근거 미확인",
    "review_retry_exhausted": "근거 검증 재시도 한도 소진",
    "source_gate_missing_count_and_direct": "적격 원문 및 직접 사례 부족",
    "source_gate_missing_count": "적격 원문 수 부족",
    "source_gate_missing_direct": "검증된 직접 사례 부족",
    "report_review_budget_exhausted": "API 사용량 또는 실행 시간 한도 도달",
    "missing_staged_failure": "게시 대기 한도까지 스테이징 리포트 없음",
    "pre_checkout_operation_unavailable": "체크아웃 전 실패로 상세 실행 기록 없음",
    "invalid_json_response": "API JSON 응답 형식 오류",
    "incomplete_model_output": "API 응답 출력 불완전",
    "daily_already_published": "해당 날짜 리포트 공개 완료",
    "already_available": "이미 생성·공개된 날짜",
    "daily_already_available": "해당 날짜 생성 완료",
    "no_recovery_backlog": "복구 대상 날짜 없음",
}
USAGE_FIELDS = {"requests", "responses", "failed_requests", "unmetered_responses",
                "incomplete_responses", "input_tokens", "output_tokens", "total_tokens",
                "cached_input_tokens", "reasoning_output_tokens", "web_search_calls",
                "duration_seconds"}
STAGES = {"research", "source_assessment", "case_reassessment", "evidence_plan",
          "writing", "repair", "quotation_repair", "whole_review", "claim_review",
          "claim_repair", "final_quality_review", "topic_selection", "other"}
QUALITY_CODES = {"source_count_below_six", "direct_case_missing", "source_language_group_missing",
                 "plan_coverage_below_target", "plan_required_field_missing", "plan_source_coverage",
                 "source_usage_plan_missing", "draft_source_unused", "case_binding_missing",
                 "source_gate_zero_qualified", "alternate_topic_selected", "case_omitted"}
SLOTS = {"daily", "recovery", "manual", "legacy"}
BASIS = {"python_exception", "actions_step_completed", "log_error_observed", "not_observed"}

def code(value):
    return value if isinstance(value, str) and CODE.fullmatch(value) else ""

def ident(value):
    s=str(value)
    return s if ID.fullmatch(s) else ""

def stamp(value):
    if not isinstance(value,str) or len(value)>45 or not DATESTAMP.match(value):
        return None
    try:
        dt=datetime.fromisoformat(value.replace("Z","+00:00"))
        return dt.isoformat() if dt.tzinfo is not None else None
    except ValueError:
        return None

def public_title(value):
    # Topic titles are planned public editorial metadata, not exception text.
    if not isinstance(value,str) or not 0<len(value)<=300 or any(c in value for c in "\n\r\x00<>"):
        return ""
    if re.search(r"https?://|(?:sk|ghp|github_pat)[_-][A-Za-z0-9_-]{12,}|(?:api[_ -]?key|token|password)\s*[:=]",value,re.I):
        return ""
    return value

def numbers(value, allowed):
    if not isinstance(value,dict):return {}
    return {k:v for k,v in value.items() if k in allowed and type(v) in (int,float)
            and math.isfinite(v) and 0<=v<=10**12}

def usage(value):
    if not isinstance(value,dict):return None
    total=numbers(value.get("totals"),USAGE_FIELDS)
    if "total_tokens" not in total:return None
    x=value["totals"].get("complete_response_usage")
    if type(x) is bool:total["complete_response_usage"]=x
    stages=value.get("stages",{})
    result={"totals":total,"stages":{k:numbers(v,USAGE_FIELDS) for k,v in stages.items() if k in STAGES}
            if isinstance(stages,dict) else {}}
    extra=numbers(value.get("new_verification_stages"),USAGE_FIELDS)
    if extra:result["new_verification_stages"]=extra
    return result

def quality(value):
    if not isinstance(value,dict) or value.get("mode")!="observation_v1":return None
    if value.get("result") not in {"PASS","PASS_WITH_WARNINGS"} or value.get("strict_result") not in {"PASS","FAIL"}:return None
    warnings=value.get("warnings",[])
    codes={w["code"] for w in warnings[:100] if isinstance(w,dict) and w.get("code") in QUALITY_CODES} if isinstance(warnings,list) else set()
    metrics=value.get("metrics",{})
    diversity=numbers(metrics.get("language_diversity"),{"korean","foreign","unknown"}) if isinstance(metrics,dict) else {}
    # Backward compatibility: old language warnings are observations only.
    legacy_diversity="source_language_group_missing" in codes
    codes.discard("source_language_group_missing")
    return {"result":"PASS" if value["result"]=="PASS_WITH_WARNINGS" and not codes and legacy_diversity else value["result"],"strict_result":value["strict_result"],
            "warning_codes":sorted(codes),
            "language_diversity":diversity or None,
            "legacy_language_observation":legacy_diversity}

def summarize(record, run_id, attempt=1, run_number=None, *, origin="operation_artifact"):
    if not isinstance(record,dict) or record.get("schema_version")!=1 or ident(record.get("run_id"))!=ident(run_id):
        raise ValueError("operation identity mismatch")
    rid=ident(run_id);attempt=ident(attempt)
    if not rid or not attempt or (record.get("run_attempt") and ident(record["run_attempt"])!=attempt):
        raise ValueError("operation attempt mismatch")
    kind=record.get("kind")
    if kind not in {"generation","publication"}:raise ValueError("unknown operation kind")
    state=record.get("status")
    if state not in STATUS:state="unknown"
    phase=code(record.get("failure_stage") or record.get("phase"))
    reason_code=code(record.get("reason_code"))
    dates=record.get("selected_dates",[])
    selected_dates=sorted({d for d in dates if valid_date(d)})[:10] if isinstance(dates,list) else []
    basis=record.get("decision_time_basis")
    result={
        "run_id":rid,"run_attempt":attempt,"run_number":ident(run_number) or None,
        "run_url":f"https://github.com/{REPO}/actions/runs/{rid}",
        "kind":kind,"status":state,"origin":origin,
        "event":record.get("event") if record.get("event") in {"schedule","workflow_dispatch"} else "",
        "slot":record.get("slot") if record.get("slot") in SLOTS else "",
        "scheduled_date":valid_date(record.get("scheduled_date")),
        "selected_date":valid_date(record.get("selected_date")),
        "selected_dates":selected_dates,
        "topic":public_title(record.get("topic")),"category":public_title(record.get("category")),
        "started_at_utc":stamp(record.get("started_at_utc")),
        "decision_at_utc":stamp(record.get("decision_at_utc")) if basis in {"python_exception","actions_step_completed","log_error_observed"} else None,
        "decision_time_basis":basis if basis in BASIS else "not_observed",
        "observed_at_utc":stamp(record.get("observed_at_utc")),
        "completed_at_utc":stamp(record.get("completed_at_utc")),
        "failure_stage":phase if state in {"failed","cancelled","timed_out"} else "",
        "reason_code":reason_code,
        "reason":REASON_CODES.get(reason_code,PHASES.get(phase,"실패 단계 또는 원인 미확인")) if state in {"failed","cancelled","timed_out"} or reason_code else "",
        "failure_field":code(record.get("failure_field")),
        "main_push_completed_at_utc":stamp(record.get("main_push_completed_at_utc")),
        "pages_verified_at_utc":stamp(record.get("pages_verified_at_utc")),
        "api_usage":usage(record.get("api_usage")),
        "source_quality":quality(record.get("source_quality")),
    }
    return result

def trusted(run, rid):
    return (str(run.get("id"))==str(rid) and run.get("head_branch")=="main"
            and run.get("head_repository",{}).get("full_name")==REPO
            and run.get("path") in WORKFLOWS and run.get("event") in {"schedule","workflow_dispatch"}
            and run.get("status")=="completed")

def decode_artifact(data, digest):
    if not isinstance(digest,str) or digest!="sha256:"+hashlib.sha256(data).hexdigest() or not 0<len(data)<=1024*1024:
        raise ValueError("operation artifact digest or size invalid")
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        if z.namelist()!=["attempt.json"] or z.getinfo("attempt.json").file_size>128*1024:
            raise ValueError("operation artifact contents invalid")
        return json.loads(z.read("attempt.json"))

def observed_record(client,run):
    rid=int(run["id"])
    from journal_operation_log import STEP_NAMES
    jobs=client.get(f"/actions/runs/{rid}/jobs?filter=latest").get("jobs",[])
    failed=next((s for j in jobs for s in j.get("steps",[]) if s.get("conclusion") in {"failure","cancelled","timed_out"}),{})
    end=failed.get("completed_at")
    outcome={"failure":"failed","cancelled":"cancelled","timed_out":"timed_out","success":"workflow_completed"}.get(run.get("conclusion"),"unknown")
    return {"schema_version":1,"run_id":rid,"run_attempt":run.get("run_attempt",1),"kind":WORKFLOWS[run["path"]],
            "status":outcome,"event":run["event"],"started_at_utc":run.get("run_started_at"),
            "completed_at_utc":run.get("updated_at"),
            "failure_stage":STEP_NAMES.get(failed.get("name"),"workflow"),"reason_code":run.get("conclusion"),
            "decision_at_utc":end,"decision_time_basis":"actions_step_completed" if end else "not_observed"}

def artifact_ref(items,name):
    """Only exact, unexpired run artifact IDs; never accept a model-provided URL."""
    item=next((x for x in items if x.get("name")==name and not x.get("expired") and ident(x.get("id"))),None)
    return {"id":ident(item["id"]),"expires_at":stamp(item.get("expires_at"))} if item else None

def fetch_record(client,rid):
    run=client.get(f"/actions/runs/{int(rid)}")
    if not trusted(run,rid):raise ValueError("unrelated or unfinished operation")
    kind=WORKFLOWS[run["path"]];attempt=run.get("run_attempt",1)
    name=f"journal-operation-{kind}-{rid}-{attempt}"
    try:
        artifacts=client.get(f"/actions/runs/{rid}/artifacts?per_page=30").get("artifacts",[])
        item=next((x for x in artifacts if x.get("name")==name and not x.get("expired")),None)
        if item and 0<item.get("size_in_bytes",0)<=1024*1024:
            raw=decode_artifact(client.download(item["id"]),item.get("digest"))
            if raw.get("kind")!=kind:raise ValueError("operation kind mismatch")
            raw["completed_at_utc"]=run.get("updated_at")
            result=summarize(raw,rid,attempt,run.get("run_number"))
            result["details_artifact"]=artifact_ref(artifacts,name)
            result["error_review_artifact"]=artifact_ref(artifacts,f"journal-error-review-{rid}-{attempt}")
            result["human_review_artifact"]=artifact_ref(artifacts,f"journal-human-review-{rid}-{attempt}")
            return result
    except (OSError,ValueError,KeyError,TypeError,RuntimeError,zipfile.BadZipFile) as exc:
        print("Operation artifact unavailable:",rid,type(exc).__name__)
    return summarize(observed_record(client,run),rid,attempt,run.get("run_number"),origin="actions_metadata")

def merge_history(existing,new):
    result={}
    for entry in list(existing)+list(new):
        if not isinstance(entry,dict) or not ident(entry.get("run_id")) or not ident(entry.get("run_attempt")):continue
        key=(entry["run_id"],entry["run_attempt"])
        prev=result.get(key)
        priority={"operation_artifact":3,"actions_log":2,"actions_metadata":1}
        if prev and priority.get(prev.get("origin"),0)>priority.get(entry.get("origin"),0):continue
        result[key]=entry
    return sorted(result.values(),key=lambda r:(r.get("started_at_utc") or r.get("completed_at_utc") or "",int(r["run_id"]),int(r["run_attempt"])),reverse=True)[:600]

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--run-id",type=int)
    parser.add_argument("--recent",action="store_true")
    parser.add_argument("--output",default="public/operation-history.json")
    a=parser.parse_args()
    path=Path(a.output)
    old=load_json(path,[])
    if not isinstance(old,list):raise ValueError("invalid operation history")
    client=GitHubArtifacts(REPO,os.environ["GH_TOKEN"])
    ids=set()
    if a.run_id:ids.add(a.run_id)
    if a.recent:
        present={(x["run_id"],x["run_attempt"]) for x in old if x.get("origin") in {"operation_artifact","actions_log"} and (x.get("origin")=="actions_log" or "details_artifact" in x)}
        for workflow in WORKFLOWS:
            filename=workflow.rsplit("/",1)[-1]
            runs=client.get(f"/actions/workflows/{filename}/runs?branch=main&status=completed&per_page=12").get("workflow_runs",[])
            for run in runs:
                if trusted(run,run.get("id")) and (str(run["id"]),str(run.get("run_attempt",1))) not in present:
                    ids.add(run["id"])
    if not ids:return
    new=[]
    for rid in sorted(ids):
        try:new.append(fetch_record(client,rid))
        except (OSError,ValueError,KeyError,TypeError,RuntimeError) as exc:print("Operation lookup unavailable:",rid,type(exc).__name__)
    if new:save_json_atomic(path,merge_history(old,new))
    print("Public operation history:",len(new),"validated run records; no AI calls")

if __name__=="__main__":main()
