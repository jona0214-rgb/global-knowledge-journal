"""CLI for workflow summaries, per-run metadata and daily deadline audits."""
from __future__ import annotations

import argparse
from datetime import datetime,timedelta
import json
import os
from pathlib import Path
import subprocess

from report_pipeline.operation_log import OperationLog,finalize,audit_day,KST
from report_pipeline.json_store import load_json,save_json_atomic

ROOT=Path(__file__).resolve().parents[1]
STEP_NAMES={
 "Wait for the 00:00 KST generation gate":"gate","Wait for the 07:00 KST publication gate":"gate",
 "Checkout repository":"checkout","Checkout main":"checkout","Prepare scheduled staging branch":"staging",
 "Set up Python":"setup","Install Python dependencies":"dependencies","Prepare and verify Korean PDF font file":"font",
 "Install Playwright browser":"browser","Restore trusted source recovery checkpoint":"restore","Generate API report":"generate",
 "Build and validate public knowledge data":"knowledge","Commit generated report":"commit",
 "Wait for a staged report":"wait_staged","Promote staged report to main":"promote",
 "Verify report is visible on GitHub Pages":"verify","Report missing staged output":"missing_staged",
}
def step_times():
    """Actions API supplies actual step end timestamps when available."""
    rid=os.getenv("GITHUB_RUN_ID","")
    repo=os.getenv("GITHUB_REPOSITORY","")
    if not rid.isdigit() or not repo:return {}
    try:
        raw=subprocess.check_output(["gh","api",f"repos/{repo}/actions/runs/{rid}/jobs?filter=latest"],timeout=12)
        jobs=json.loads(raw)["jobs"]
        return {STEP_NAMES[s["name"]]:s["completed_at"] for j in jobs for s in j.get("steps",[])
                if s.get("name") in STEP_NAMES and s.get("conclusion") in {"failure","cancelled"} and s.get("completed_at")}
    except (OSError,ValueError,KeyError,subprocess.SubprocessError):
        return {}
def summary(record):
    path=os.getenv("GITHUB_STEP_SUMMARY","")
    keys=("kind","status","scheduled_date","selected_date","selected_dates","slot","phase",
          "failure_stage","reason_code","reason","decision_at_utc","decision_at_kst","decision_time_basis",
          "observed_at_kst","main_push_completed_at_utc","pages_verified_at_utc",
          "report_date","cutoff_at_kst","generation_status","publication_status","checked_at_kst",
          "generation_run_url","publication_run_url","pages_visibility_at_cutoff","pages_visible_at_utc","run_url")
    # Prevent model/exception text and untrusted metadata from injecting markup.
    def esc(val):return str(val).replace("|","\\|").replace("\n"," ").replace("\r"," ")[:500]
    lines=["## Journal operation record","", "| 항목 | 값 |","|---|---|"]
    lines.extend(f"| {key} | {esc(record[key]) if record[key] is not None else '미확인'} |" for key in keys if key in record)
    usage=record.get("api_usage",{}).get("totals",{})
    if usage:lines.append(f"| API total tokens | {int(usage.get('total_tokens',0))} |")
    if record.get("attempts"):
        lines.extend(["","### 관련 실행","", "| Run | 상태 | 실패 단계 | 원인 | 중단 시각(KST) |","|---|---|---|---|---|"])
        for item in record["attempts"]:
            lines.append("| "+" | ".join(esc(item.get(k) or "미확인") for k in ("run_url","status","failure_stage","reason_code","decision_at_kst"))+" |")
    if path:
        with Path(path).open("a",encoding="utf-8") as f:f.write("\n"+"\n".join(lines)+"\n")
    print("Journal operation record: "+json.dumps(record,ensure_ascii=False))
def from_git(ref,path):
    try:
        return json.loads(subprocess.check_output(["git","show",f"{ref}:{path}"],cwd=ROOT,stderr=subprocess.DEVNULL,timeout=10))
    except (OSError,ValueError,subprocess.SubprocessError):return []
def recent_attempt_records(day):
    """Read only bounded, integrity-checked metadata artifacts from main.
    No raw originals, draft or API debug artifacts are accessed.
    """
    import hashlib,io,zipfile
    from restore_source_checkpoint import GitHubArtifacts
    repo=os.getenv("GITHUB_REPOSITORY","")
    token=os.getenv("GH_TOKEN","")
    if not repo or not token:return []
    client=GitHubArtifacts(repo,token)
    records=[]
    try:
        artifacts=client.get("/actions/artifacts?per_page=100").get("artifacts",[])
        scanned=0
        for item in artifacts:
            name=item.get("name","")
            if not name.startswith(("journal-operation-generation-","journal-operation-publication-")) or item.get("expired"):continue
            if scanned>=20:break
            scanned+=1
            parent=item.get("workflow_run") or {}
            if parent.get("head_branch")!="main":continue
            rid=parent.get("id")
            if not isinstance(rid,int):continue
            run=client.get(f"/actions/runs/{rid}")
            if run.get("path") not in {".github/workflows/daily-report.yml",".github/workflows/publish-report.yml"} or run.get("head_repository",{}).get("full_name")!=repo:continue
            if not 0<item.get("size_in_bytes",0)<=1024*1024:continue
            data=client.download(item["id"])
            if item.get("digest")!="sha256:"+hashlib.sha256(data).hexdigest():continue
            with zipfile.ZipFile(io.BytesIO(data)) as z:
                if z.namelist()!=["attempt.json"] or z.getinfo("attempt.json").file_size>128*1024:continue
                record=json.loads(z.read("attempt.json"))
            if not isinstance(record,dict) or record.get("schema_version")!=1 or str(record.get("run_id"))!=str(rid):continue
            if record.get("selected_date")==day or day in record.get("selected_dates",[]) or record.get("scheduled_date")==day:
                records.append(record)
    except (OSError,ValueError,TypeError,KeyError,RuntimeError,zipfile.BadZipFile) as exc:
        print("Attempt metadata lookup incomplete:",type(exc).__name__)
    return records

def observe_run(run_id):
    from report_pipeline.operation_log import now_utc,stamp,STEP_REASONS
    from restore_source_checkpoint import GitHubArtifacts
    repo=os.environ["GITHUB_REPOSITORY"]
    client=GitHubArtifacts(repo,os.environ["GH_TOKEN"])
    run=client.get(f"/actions/runs/{int(run_id)}")
    if (run.get("head_branch")!="main" or run.get("head_repository",{}).get("full_name")!=repo
        or run.get("path") not in {".github/workflows/daily-report.yml",".github/workflows/publish-report.yml"}
        or run.get("event") not in {"schedule","workflow_dispatch"}):
        raise ValueError("unrelated workflow run")
    jobs=client.get(f"/actions/runs/{int(run_id)}/jobs?filter=latest").get("jobs",[])
    failed=[(STEP_NAMES.get(step.get("name"),"workflow"),step.get("completed_at"),step.get("conclusion"))
            for job in jobs for step in job.get("steps",[]) if step.get("conclusion") in {"failure","cancelled","timed_out"}]
    phase,decision,conclusion=failed[0] if failed else ("workflow",None,run.get("conclusion"))
    return {"schema_version":1,"kind":"workflow_failure_observation","run_id":str(run_id),"run_url":run.get("html_url"),
            "workflow":run.get("name"),"status":run.get("conclusion"),"selected_date":None,
            "failure_stage":phase,"reason_code":str(conclusion),"reason":STEP_REASONS.get(phase,"워크플로우 종료 또는 취소; 실패 단계 미확인"),
            "decision_at_utc":decision,"decision_at_kst":stamp(decision),
            "decision_time_basis":"actions_step_completed" if decision else "not_observed",
            "observed_at_utc":now_utc(),"observed_at_kst":stamp(now_utc()),
            "note":"Selected report date is not inferred from delayed run timestamp. Refer to the per-run operation metadata when present."}

def main():
    p=argparse.ArgumentParser()
    modes=p.add_subparsers(dest="mode",required=True)
    fin=modes.add_parser("finalize");fin.add_argument("--kind",choices=["generation","publication"],required=True)
    start=modes.add_parser("start");start.add_argument("--kind",choices=["generation","publication"],required=True)
    day=modes.add_parser("audit");day.add_argument("--date");day.add_argument("--output",required=True)
    obs=modes.add_parser("observe");obs.add_argument("--run-id",required=True);obs.add_argument("--output",required=True)
    a=p.parse_args()
    if a.mode=="observe":
        value=observe_run(a.run_id);save_json_atomic(Path(a.output),value);summary(value);return
    if a.mode=="audit":
        target=a.date or (datetime.now(KST).date()-timedelta(days=1)).isoformat()
        value=audit_day(target,load_json(ROOT/"public/reports.json",[]),from_git("origin/report-staging","public/reports.json"),
          load_json(ROOT/"public/generation-history.json",[]),from_git("origin/report-staging","public/generation-history.json"),attempts=recent_attempt_records(target))
        save_json_atomic(Path(a.output),value);summary(value);return
    op=OperationLog.from_env(a.kind)
    if not op:raise ValueError("operation log path missing")
    if a.mode=="start":
        op.mark("date_selection" if a.kind=="generation" else "publication")
        return
    outcomes={k:os.getenv("STEP_"+k.upper(),"") for k in set(STEP_NAMES.values())}
    # Preserve step chronological ordering instead of arbitrary mapping/set order.
    outcomes={k:outcomes[k] for k in ("gate","checkout","staging","setup","dependencies","font","browser","restore",
        "generate","knowledge","commit","wait_staged","promote","verify","missing_staged") if k in outcomes}
    value=finalize(op.data,os.getenv("JOB_STATUS","unknown"),outcomes,step_times=step_times())
    op.data=value;op.save();summary(value)
if __name__=="__main__":main()
