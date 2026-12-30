"""Metadata-only automation attempt log. Never persist arbitrary model output."""
from __future__ import annotations

from datetime import datetime, timezone, timedelta, date
from pathlib import Path
from zoneinfo import ZoneInfo
import json
import os
import re

from .json_store import load_json, save_json_atomic

KST = ZoneInfo("Asia/Seoul")
SAFE = re.compile(r"[A-Za-z0-9_.-]{1,100}")
PHASE_REASONS = {
    "date_selection": "보고서 날짜 선택 또는 기존 발행 상태 확인 실패",
    "topic_selection": "주제 선정 또는 후보 확보 실패",
    "source_pending": "검증된 원문 또는 직접 사례 확보 실패",
    "source_ready": "원문 확보 직후 작업 중단",
    "evidence_plan": "작성 근거 계획 검증 실패",
    "writing": "API 본문 응답 또는 구조 생성 실패",
    "structure": "리포트 구조 검증 실패",
    "repair": "부분 보완 및 재검증 실패",
    "review": "전체 또는 개별 주장 출처 검증 실패",
    "render": "HTML/PDF 작성 또는 무결성 검증 실패",
    "rendered": "리포트 작성 후 이력 저장 실패",
}
STEP_REASONS = {
    "gate": "예약 생성 또는 게시 게이트 처리 실패", "checkout": "저장소 체크아웃 실패",
    "staging": "report-staging 동기화 또는 rebase 실패", "setup": "Python 설정 실패",
    "dependencies": "필수 패키지 설치 실패", "font": "PDF 글꼴 검증 실패",
    "browser": "렌더링 브라우저 설치 실패", "restore": "출처 복구 체크포인트 복원 실패",
    "generate": "API 리포트 생성 실패", "knowledge": "공개 지식 데이터 구축 실패",
    "commit": "파일·근거 무결성 검증, 커밋 또는 스테이징 push 실패",
    "wait_staged": "게시 대상 스테이징 확인 실패", "promote": "공개 무결성 검증 또는 main push 실패",
    "verify": "GitHub Pages HTML/PDF 접근 검증 실패",
    "missing_staged": "게시 대기 한도까지 스테이징 리포트 없음",
}

def now_utc():
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")

def stamp(value):
    if not value:
        return None
    try:
        return datetime.fromisoformat(str(value).replace("Z","+00:00")).astimezone(KST).isoformat()
    except (ValueError, TypeError):
        return None

def safe(value, fallback=""):
    value=str(value or "")
    return value if SAFE.fullmatch(value) else fallback

def valid_date(value):
    try:
        parsed=date.fromisoformat(str(value))
        return parsed.isoformat() if parsed.isoformat()==value else None
    except (ValueError, TypeError):
        return None

def new_record(kind, env=None):
    env=os.environ if env is None else env
    rid=safe(env.get("GITHUB_RUN_ID"))
    repo=env.get("GITHUB_REPOSITORY","")
    run_url=f"https://github.com/{repo}/actions/runs/{rid}" if rid and re.fullmatch(r"[\w.-]+/[\w.-]+",repo) else ""
    return {"schema_version":1, "kind":kind, "run_id":rid,
            "run_attempt":safe(env.get("GITHUB_RUN_ATTEMPT")), "run_url":run_url,
            "event":safe(env.get("GITHUB_EVENT_NAME","local")),
            "slot":safe(env.get("REPORT_SCHEDULE_SLOT","manual")),
            "cron":env.get("REPORT_SCHEDULE_CRON","") if kind=="generation" else env.get("REPORT_PUBLICATION_CRON",""),
            "source_sha":safe(env.get("GITHUB_SHA")),
            "scheduled_date":valid_date(env.get("REPORT_SLOT_DATE")) or valid_date(env.get("REPORT_EFFECTIVE_DATE")),
            "selected_date":None, "selected_dates":[],
            "started_at_utc":env.get("REPORT_RUN_STARTED_AT") or now_utc(),
            "phase":"date_selection" if kind=="generation" else "publication",
            "status":"running", "events":[]}

class OperationLog:
    def __init__(self,path,kind):
        self.path=Path(path)
        data=load_json(self.path,{})
        self.data=data if isinstance(data,dict) and data.get("schema_version")==1 else new_record(kind)
        self.kind=kind
    @classmethod
    def from_env(cls,kind="generation"):
        path=os.getenv("REPORT_OPERATION_LOG_PATH","")
        return cls(path,kind) if path else None
    def save(self):
        self.path.parent.mkdir(parents=True,exist_ok=True)
        save_json_atomic(self.path,self.data)
    def mark(self,phase,**fields):
        ts=now_utc()
        self.data.update(fields,phase=phase)
        self.data["events"].append({"phase":phase,"at_utc":ts,"at_kst":stamp(ts)})
        self.save()
    def select(self,selected,topic=None):
        kwargs={"selected_date":valid_date(selected),"selected_dates":[selected] if valid_date(selected) else []}
        if topic:
            kwargs["topic"]=str(topic.get("topic",""))[:300]
            kwargs["category"]=str(topic.get("main_category",""))[:100]
        self.mark("topic_selection" if topic else "date_selection",**kwargs)
    def skip(self,code):
        self.mark("date_selection",status="skipped",reason_code=safe(code))
    def fail(self,error,phase,usage=None):
        ts=now_utc()
        code=safe(getattr(error,"code",None))
        if not code:
            # Classify known format/length errors without storing arbitrary
            # API response text, URLs, credentials or document passages.
            msg=str(error)
            rules=(("quotation","quotation_structure"),("외국어 출처","quotation_translation"),
                   ("필수 섹션","missing_required_sections"),("본문 총","body_length"),
                   ("문단","paragraph_structure"),("페이지","pdf_page_count"),
                   ("JSON","invalid_json_response"),("출력","incomplete_model_output"),
                   ("시간을 초과","timeout"),("원문","source_evidence_failure"))
            code=next((c for pattern,c in rules if pattern in msg),safe(type(error).__name__,"unknown"))
        self.data.update(status="failed",phase=phase,failure_stage=phase,reason_code=code,
                         error_type=safe(type(error).__name__),reason=PHASE_REASONS.get(phase,"실행 중단"),
                         decision_at_utc=ts,decision_at_kst=stamp(ts),decision_time_basis="python_exception",
                         failure_field=safe(getattr(error,"field",None)),failure_source=safe(getattr(error,"source_key",None)))
        issues=getattr(error,"issues",[]) or []
        if isinstance(issues,list):
            self.data["failure_issues"]=[{"field":safe(i.get("field")),"code":safe(i.get("code")),
                                          "classification":safe(i.get("classification")),"source_key":safe(i.get("source_key"))}
                                         for i in issues[:32] if isinstance(i,dict)]
        if usage:
            self.data["api_usage"]=usage
        self.mark(phase)
    def generated(self,usage=None):
        self.mark("rendered",status="generated_local",api_usage=usage or {})

def finalize(record,job_status,step_outcomes,env=None,step_times=None):
    """If Python did not observe the decision, use Actions' failed step end
    timestamp when available, otherwise record only observation time."""
    env=os.environ if env is None else env
    step_times=step_times or {}
    out=dict(record)
    observed=now_utc()
    out["observed_at_utc"]=observed
    out["observed_at_kst"]=stamp(observed)
    out["job_status"]=safe(job_status)
    out["step_outcomes"]={k:v for k,v in step_outcomes.items() if k in STEP_REASONS and v in {"success","failure","cancelled","skipped"}}
    out["main_push_completed_at_utc"]=env.get("REPORT_MAIN_PUSHED_AT") or None
    out["pages_verified_at_utc"]=env.get("REPORT_PAGES_VERIFIED_AT") or None
    out["pages_verified_dates"]={k[len("PAGES_VERIFIED_"):].replace("_","-"):v for k,v in env.items() if k.startswith("PAGES_VERIFIED_") and valid_date(k[len("PAGES_VERIFIED_"):].replace("_","-")) and stamp(v)}
    dates=[v for v in env.get("REPORT_PUBLISHED_DATES","").split() if valid_date(v)]
    if dates:
        out["selected_dates"]=dates
        out["selected_date"]=max(dates)
    if out["kind"]=="publication" and not out.get("selected_date"):
        out["scheduled_date"]=valid_date(env.get("REPORT_SLOT_DATE")) or valid_date(env.get("REPORT_EFFECTIVE_DATE"))
    if job_status in {"failure","cancelled"}:
        failed=next((k for k,v in out["step_outcomes"].items() if v in {"failure","cancelled"}), "workflow")
        if out.get("status")!="failed":
            exact=step_times.get(failed)
            out.update(status="cancelled" if job_status=="cancelled" else "failed",
                       failure_stage=failed,reason_code=safe(failed)+"_"+job_status,
                       reason=STEP_REASONS.get(failed,"워크플로우 실행 실패 또는 취소"),
                       decision_at_utc=exact or None,decision_at_kst=stamp(exact),
                       decision_time_basis="actions_step_completed" if exact else "not_observed")
        # Python failure retains exact exception time; a separate step outcome
        # is recorded even when rendering/commit occurs after generation.
    elif job_status=="success" and env.get("REPORT_PUBLICATION_SKIPPED")=="1":
        out["status"]="skipped";out["reason_code"]="daily_already_published"
    elif job_status=="success" and out.get("status")!="skipped":
        if out["kind"]=="generation":
            out["status"]="staged" if out.get("event")=="schedule" else "generated"
        elif out.get("pages_verified_at_utc"):
            out["status"]="published_verified"
        else:
            out["status"]="publication_unverified"
    return out

def audit_day(day,main_catalog,staged_catalog,main_history,staged_history,checked_at=None,attempts=None):
    """Read-only end-of-day audit. Late observations must not imply on-time publication."""
    target=date.fromisoformat(day)
    cutoff=datetime.combine(target+timedelta(days=1),datetime.min.time(),tzinfo=KST)
    checked=checked_at or now_utc()
    def row(rows):
        return next((x for x in rows if isinstance(x,dict) and x.get("date")==day and x.get("status","published_api")=="published_api"),None)
    main=row(main_catalog);stage=row(staged_catalog)
    history=row(main_history) or row(staged_history) or {}
    gen=history.get("catalog_updated_at") or history.get("generation_completed_at")
    pushed=history.get("publication_pushed_at")
    def before(value):
        if not value:return None
        try:return datetime.fromisoformat(value.replace("Z","+00:00"))<cutoff
        except (TypeError,ValueError):return None
    relevant=[x for x in (attempts or []) if x.get("selected_date")==day or day in x.get("selected_dates",[]) or x.get("scheduled_date")==day]
    verified=[x.get("pages_verified_dates",{}).get(day) for x in relevant if isinstance(x.get("pages_verified_dates"),dict)]
    verified=sorted(v for v in verified if v and stamp(v))
    actual_visible_at=verified[0] if verified else None
    actual_main_push=[x.get("main_push_completed_at_utc") for x in relevant if day in x.get("selected_dates",[]) and x.get("main_push_completed_at_utc")]
    if actual_main_push:pushed=min(actual_main_push)
    gen_ok=before(gen) if main or stage else False
    pub_ok=before(pushed) if main else False
    gen_state="on_time" if gen_ok is True else ("late" if gen_ok is False and (main or stage) else ("unknown" if main or stage else "missing"))
    pub_state="on_time_main_record" if pub_ok is True else ("late" if pub_ok is False and main else ("unknown" if main else "missing"))
    if actual_visible_at:pub_state="verified_on_time" if before(actual_visible_at) else "first_verified_late"
    reason=("generation_not_complete_by_cutoff" if gen_ok is not True else
            "publication_not_complete_by_cutoff" if pub_ok is not True else
            "deadline_met" if before(actual_visible_at) is True else
            "pages_first_verified_late" if actual_visible_at else "pages_verification_time_unknown")
    return {"schema_version":1,"kind":"daily_deadline_audit","report_date":day,
            "cutoff_at_kst":cutoff.isoformat(),"checked_at_utc":checked,"checked_at_kst":stamp(checked),
            "generation_status":gen_state,"publication_status":pub_state,
            "main_catalog_present":bool(main),"staging_catalog_present":bool(stage),
            "generation_completed_at_utc":gen,"publication_recorded_at_utc":pushed,
            "generation_run_url":history.get("run_url"),"publication_run_url":history.get("publication_run_url"),
            "reason_code":reason,
            "pages_visible_at_utc":actual_visible_at,
            "pages_visibility_at_cutoff":"verified_on_time" if before(actual_visible_at) is True else
                ("first_verified_late" if actual_visible_at else "not_proven_by_catalog_alone"),
            "attempts":[{k:x.get(k) for k in ("run_id","run_url","kind","slot","selected_date","selected_dates","status",
                 "failure_stage","reason_code","reason","decision_at_utc","decision_at_kst","decision_time_basis")} for x in relevant],
            "note":"Failure decision timestamps are recorded by per-run attempt logs; absence alone does not establish a failure cause."}
