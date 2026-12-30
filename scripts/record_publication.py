import argparse
import os
import json
import subprocess
from datetime import datetime, time, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from report_pipeline.json_store import load_json as load_json_file
from report_pipeline.json_store import save_json_atomic


ROOT_DIR = Path(__file__).resolve().parents[1]
PUBLIC_DIR = ROOT_DIR / "public"
LATEST_PATH = PUBLIC_DIR / "latest.json"
REPORTS_PATH = PUBLIC_DIR / "reports.json"
HISTORY_PATH = PUBLIC_DIR / "generation-history.json"
STATUS_PATH = PUBLIC_DIR / "generation-status.json"
KST = ZoneInfo("Asia/Seoul")


def load_json(path: Path, default):
    return load_json_file(path, default)


def save_json(path: Path, value) -> None:
    save_json_atomic(path, value)


def publication_metadata(published_at: datetime) -> dict:
    published_at = published_at.astimezone(timezone.utc)
    publication_date = published_at.astimezone(KST).date()
    target = datetime.combine(publication_date, time(7, 0), tzinfo=KST)
    server_url = os.getenv("GITHUB_SERVER_URL", "https://github.com").rstrip("/")
    repository = os.getenv("GITHUB_REPOSITORY", "").strip()
    run_id = os.getenv("GITHUB_RUN_ID", "").strip()
    run_url = (
        f"{server_url}/{repository}/actions/runs/{run_id}"
        if repository and run_id
        else ""
    )
    return {
        "publication_target_kst": target.isoformat(),
        "publication_pushed_at": published_at.isoformat().replace("+00:00", "Z"),
        "publication_schedule_cron": os.getenv(
            "REPORT_PUBLICATION_CRON", ""
        ).strip(),
        "publication_run_id": run_id,
        "publication_run_url": run_url,
    }


def new_report_dates(base_reports, staged_reports):
    """A staging branch may contain multiple report dates, or only metadata."""
    def dates(rows):
        return {str(x["date"]) for x in rows if isinstance(x,dict) and x.get("status")=="published_api" and x.get("date")}
    return sorted(dates(staged_reports)-dates(base_reports))


def git_catalog(ref):
    return json.loads(subprocess.check_output(["git","show",f"{ref}:public/reports.json"],cwd=ROOT_DIR))


def record_publications(published_at, dates):
    if not dates:
        raise ValueError("신규 스테이징 발행 날짜 없음")
    catalog=load_json(REPORTS_PATH,[])
    latest=load_json(LATEST_PATH,{})
    known={x["date"]:x for x in catalog if isinstance(x,dict) and x.get("date")}
    if latest.get("date"):known.setdefault(latest["date"],latest)
    history=load_json(HISTORY_PATH,[])
    if not isinstance(history,list):history=[]
    metadata=publication_metadata(published_at)
    # Recorded before the actual git push; exact completed push and Pages
    # verification are separately captured by the workflow operation log.
    metadata["publication_timestamp_basis"]="before_main_push"
    rows=[]
    for report_date in sorted(set(dates)):
        report=known.get(report_date)
        if not report or report.get("status","published_api")!="published_api":
            raise ValueError("신규 발행 대상이 API 카탈로그에 없음")
        entry=next((x for x in history if isinstance(x,dict) and str(x.get("date",""))==report_date),None)
        if entry is None:
            entry={"date":report_date,"title":report.get("title",""),"status":"published_api"}
            history.insert(0,entry)
        entry.update(metadata)
        rows.append(entry)
    # Preserve every newly promoted date; retain last 30 otherwise.
    history.sort(key=lambda x:str(x.get("catalog_updated_at") or x.get("date","")),reverse=True)
    history=history[:30]
    save_json(HISTORY_PATH,history)
    save_json(STATUS_PATH,max(rows,key=lambda x:x["date"]))
    return sorted(set(dates))


def record_publication(published_at: datetime) -> str:
    latest = load_json(LATEST_PATH,{})
    report_date = str(latest.get("date","")).strip()
    if not report_date:
        raise ValueError("public/latest.json에서 공개할 리포트 날짜를 찾지 못했습니다.")
    return record_publications(published_at,[report_date])[0]


def append_github_env(report_date: str) -> None:
    github_env = os.getenv("GITHUB_ENV", "").strip()
    if github_env:
        with Path(github_env).open("a", encoding="utf-8") as env_file:
            env_file.write(f"\nREPORT_EFFECTIVE_DATE={report_date}\n")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--published-at",
        help="UTC ISO timestamp; defaults to the current time",
    )
    parser.add_argument("--base",help="Base git ref for newly staged dates")
    parser.add_argument("--head",help="Staging git ref for date discovery")
    parser.add_argument("--list-new-dates",action="store_true")
    args = parser.parse_args()
    if args.list_new_dates:
        if not args.base or not args.head:raise ValueError("base and head required")
        print(" ".join(new_report_dates(git_catalog(args.base),git_catalog(args.head))))
        return
    published_at = (
        datetime.fromisoformat(args.published_at.replace("Z", "+00:00"))
        if args.published_at
        else datetime.now(timezone.utc)
    )
    if args.base:
        dates=record_publications(published_at,new_report_dates(git_catalog(args.base),load_json(REPORTS_PATH,[])))
    else:
        dates=[record_publication(published_at)]
    append_github_env(max(dates))
    github_env=os.getenv("GITHUB_ENV","")
    if github_env:
        with Path(github_env).open("a",encoding="utf-8") as f:
            f.write("REPORT_PUBLISHED_DATES="+" ".join(dates)+"\n")
    print("공개 타임라인 기록 완료: "+" ".join(dates))


if __name__ == "__main__":
    main()
