"""Read-only operational, source-quality and API-usage KPI summary.

Supply trusted MAIN operation artifacts, public operation-history fallback rows
and daily deadline audit artifacts. Never treat a missing measurement as zero.
"""
import argparse
from collections import Counter,defaultdict
from datetime import date,datetime,timedelta
import json
from pathlib import Path
from zoneinfo import ZoneInfo

MODE="observation_v1"
KST=ZoneInfo("Asia/Seoul")
FAILED={"failed","cancelled","timed_out","failure","timeout"}
GEN_OK={"staged","generated"}
PUB_OK={"published_verified"}

def obj(value):
    return value if isinstance(value,dict) else {}

def records(value):
    return [r for r in value if isinstance(r,dict)] if isinstance(value,list) else [value] if isinstance(value,dict) else []

def valid_day(value):
    try:
        return date.fromisoformat(value).isoformat() if isinstance(value,str) and len(value)==10 else None
    except ValueError:return None

def time_kst(value):
    try:
        t=datetime.fromisoformat(value.replace("Z","+00:00"))
        return t.astimezone(KST) if t.tzinfo else None
    except (ValueError,TypeError,AttributeError):return None

def operation_day(row):
    # A backlog recovery is an operation on the execution day, not the old
    # target date. Prefer the recorded KST slot date; fallback to actual start.
    started=time_kst(row.get("started_at_utc"))
    return valid_day(row.get("scheduled_date")) or (started.date().isoformat() if started else None) or valid_day(row.get("selected_date"))

def date_basis(row):
    if valid_day(row.get("scheduled_date")):return "scheduled_date"
    if time_kst(row.get("started_at_utc")):return "actual_start_kst"
    return "target_date_fallback" if valid_day(row.get("selected_date")) else "unknown"

def identity(row):
    rid=str(row.get("run_id") or "")
    attempt=str(row.get("run_attempt") or "")
    if not rid.isdigit():return None
    return rid,attempt if attempt.isdigit() else "unknown"

def weight(row):
    # Detailed artifacts outrank the censored public view of the same run.
    q=obj(row.get("source_quality"))
    raw=int(row.get("schema_version")==1 or q.get("mode")==MODE)
    origin={"operation_artifact":3,"actions_log":2,"actions_metadata":1}.get(row.get("origin"),0)
    return (raw,origin,int(bool(row.get("api_usage"))),int(bool(q.get("metrics"))))

def dedupe(attempts):
    result={}
    for row in attempts:
        if not isinstance(row,dict) or row.get("kind") not in {"generation","publication"}:continue
        if row.get("head_branch") not in (None,"","main"):continue
        if row.get("event") not in (None,"","schedule","workflow_dispatch"):continue
        if row.get("mode")=="mock" or row.get("report_mode")=="mock":continue
        key=identity(row)
        if not key:continue
        prev=result.get(key)
        if prev is None:result[key]=row
        else:
            winner,other=(row,prev) if weight(row)>weight(prev) else (prev,row)
            # Same run+attempt only. Retain fallback timestamps/metadata absent
            # from the preferred artifact, but never overwrite observed values.
            merged=dict(other)
            merged.update({k:v for k,v in winner.items() if v is not None and v!=""})
            result[key]=merged
    # Missing attempt numbers remain ambiguous whenever a known attempt of
    # the same run exists; summarize() reports but never double-counts them.
    return result

def rows(counter,names):
    return [dict(zip(names,key))|{"count":count} for key,count in sorted(counter.items())]

def ratio(n,d):
    return round(n/d*100,2) if d else None

def normalized_status(row):
    state=row.get("status") or "unknown"
    return {"failure":"failed","timeout":"timed_out"}.get(state,state)

def publication_timing(day,audits,attempts,current):
    """Pages visibility and main push are distinct; first late check != late posting."""
    cutoff=datetime.combine(date.fromisoformat(day)+timedelta(days=1),datetime.min.time(),tzinfo=KST)
    relevant=audits.get(day,[])
    if day not in current:
        return "missing_main_catalog"
    pages=[];push=[]
    for audit in relevant:
        t=time_kst(audit.get("pages_visible_at_utc"))
        if t:pages.append(t)
        # Only actual verified publication timestamp from attempt below is
        # sufficient to call main push late. Audit recorded status is separate.
    for row in attempts:
        if row.get("kind") not in {"generation","publication"}:continue
        selected=set(row.get("selected_dates") or [])
        if row.get("selected_date"):selected.add(row["selected_date"])
        visible=time_kst(obj(row.get("pages_verified_dates")).get(day))
        if visible:pages.append(visible)
        if day in selected and row.get("kind")=="publication":
            t=time_kst(row.get("main_push_completed_at_utc"))
            if t:push.append(t)
            # Date-specific evidence from an individual publication only.
            if len(selected)==1 and row.get("status")=="published_verified":
                t=time_kst(row.get("pages_verified_at_utc"))
                if t:pages.append(t)
    if pages and min(pages)<cutoff:return "pages_verified_on_time"
    if push and min(push)>=cutoff:return "main_pushed_late"
    # Audit may explicitly label its main publication record late; do not
    # present it as known actual Pages arrival time.
    if any(a.get("publication_status")=="late" for a in relevant):return "main_record_late"
    if pages or any(a.get("publication_status")=="first_verified_late" for a in relevant):return "pages_first_verified_late"
    if (push and min(push)<cutoff) or any(a.get("publication_status")=="on_time_main_record" for a in relevant):return "main_on_time_pages_unverified"
    return "catalog_present_timing_unknown"

def summarize(history,catalog,attempts,start,end,*,daily_audits=(),as_of=None):
    first,last=date.fromisoformat(start),date.fromisoformat(end)
    if last<first:raise ValueError("invalid day range")
    today=(date.fromisoformat(as_of) if isinstance(as_of,str) else as_of) or datetime.now(KST).date()
    dates={(first+timedelta(days=i)).isoformat() for i in range((last-first).days+1)}
    closed={d for d in dates if d<today.isoformat()}
    current={r["date"]:r for r in catalog if r.get("date") in dates and r.get("status")=="published_api"}
    publications={r["date"]:r for r in history if r.get("date") in current and obj(r.get("source_quality")).get("mode")==MODE}
    unique=dedupe(attempts)
    known_ids={rid for rid,attempt in unique if attempt!="unknown"}
    ambiguous={k for k in unique if k[1]=="unknown" and k[0] in known_ids}
    in_period={k:r for k,r in unique.items() if k not in ambiguous and operation_day(r) in dates}
    unassigned=sum(operation_day(r) is None for k,r in unique.items() if k not in ambiguous)
    audit_by_day=defaultdict(list)
    for row in daily_audits:
        if row.get("kind")=="daily_deadline_audit" and row.get("report_date") in dates:
            audit_by_day[row["report_date"]].append(row)
    timing={d:publication_timing(d,audit_by_day,unique.values(),current) for d in sorted(closed)}
    timing_counts=Counter(timing.values())
    pending=sorted(dates-closed)
    by_category=defaultdict(Counter);warnings=Counter();diagnostics=Counter();outcomes=Counter()
    failures=Counter();operation_groups=Counter();operation_outcomes=Counter();observed_failures=Counter()
    funnel=Counter();usage_totals=Counter();tokens_by_stage=Counter();measured_by_stage=Counter()
    diversity=Counter();quality_coverage=Counter();cost_coverage=Counter();failed_targets=Counter();final_usage=Counter();strict_quality=Counter()
    blocked_by_kind=Counter();success_class=Counter();catalog_quality=Counter();date_bases=Counter()
    all_recorded_requests=0;request_count_observed=0
    for row in in_period.values():
        kind=row["kind"];state=normalized_status(row);slot=row.get("slot") or "unknown"
        event=row.get("event") or "unknown";cat=row.get("category") or "unknown"
        q=obj(row.get("source_quality"))
        date_bases[date_basis(row)]+=1
        outcomes[state]+=1;operation_groups[(kind,slot,event)]+=1;operation_outcomes[(kind,slot,state)]+=1
        by_category[cat]["operations"]+=1
        if state in FAILED:
            phase=row.get("failure_stage") or "unknown";reason=row.get("reason_code") or "unknown"
            failures[(phase,reason)]+=1;blocked_by_kind[(kind,phase,reason)]+=1
            if valid_day(row.get("selected_date")):failed_targets[row["selected_date"]]+=1
        if state in (GEN_OK if kind=="generation" else PUB_OK):success_class[kind]+=1
        if kind=="publication":continue # publication does not consume report-generation API
        usage=obj(row.get("api_usage"))
        aggregate=obj(usage.get("totals") or usage.get("total"))
        if type(aggregate.get("requests")) is int and aggregate["requests"]>=0:
            all_recorded_requests+=aggregate["requests"];request_count_observed+=1
        # Ledger zero with all responses unmetered is not true zero usage.
        complete=aggregate.get("complete_response_usage")
        measured=type(aggregate.get("total_tokens")) is int and (aggregate["total_tokens"]>0 or aggregate["total_tokens"]==0 and complete is True)
        if measured:
            cost_coverage["measured_attempts"]+=1
            cost_coverage["complete" if complete is True else "partial" if complete is False else "completeness_unknown"]+=1
            for k in ("requests","input_tokens","output_tokens","total_tokens"):
                if type(aggregate.get(k)) is int and aggregate[k]>=0:usage_totals[k]+=aggregate[k]
            for stage,stats in obj(usage.get("stages")).items():
                if isinstance(stats,dict) and type(stats.get("total_tokens")) is int and (
                    stats["total_tokens"]>0 or stats["total_tokens"]==0 and (stats.get("complete_response_usage") is True or complete is True)):
                    tokens_by_stage[stage]+=stats["total_tokens"];measured_by_stage[stage]+=1
        elif state=="skipped" and not aggregate:cost_coverage["skipped_no_api_expected"]+=1
        else:cost_coverage["unmeasured_attempts"]+=1
        # Public sanitized rows prove a summary exists, but cannot replace
        # raw observation stage metrics and diagnostics in this denominator.
        if q.get("mode")!=MODE:
            quality_coverage["summary_only" if q.get("result") in {"PASS","PASS_WITH_WARNINGS"} else "no_observation"]+=1
            # The public summary may retain specifically measured language
            # counts even when detailed collection telemetry is unavailable.
            languages=obj(q.get("language_diversity"))
            if languages:
                diversity["measured_attempts"]+=1;diversity["summary_only_measured_attempts"]+=1
                for k in ("korean","foreign","unknown"):
                    if type(languages.get(k)) is int:diversity[k+"_selected"]+=languages[k]
                diversity["with_foreign"]+=int(languages.get("foreign",0)>0)
            elif q.get("legacy_language_observation") or "source_language_group_missing" in (q.get("warning_codes") or []):
                diversity["legacy_single_language_observation"]+=1
            continue
        if not (q.get("metrics") or q.get("warnings") or q.get("diagnostics") or q.get("previous_topics")):
            quality_coverage["initialized_without_source_observation"]+=1
            continue
        quality_coverage["detailed_observations"]+=1
        by_category[cat]["source_observations"]+=1
        if state in FAILED:observed_failures[(row.get("failure_stage") or "unknown",row.get("reason_code") or "unknown")]+=1
        for w in records(q.get("warnings")):
            if w.get("code")=="source_language_group_missing":
                diversity["legacy_single_language_observation"]+=1;continue
            warnings[(cat,w.get("stage") or "unknown",w.get("code") or "unknown",w.get("action") or "unknown")]+=1
        languages=obj(obj(q.get("metrics")).get("language_diversity"))
        if languages:
            diversity["measured_attempts"]+=1
            for k in ("korean","foreign","unknown"):
                if type(languages.get(k)) is int:diversity[k+"_selected"]+=languages[k]
            diversity["with_foreign"]+=int(languages.get("foreign",0)>0)
        final=obj(obj(q.get("metrics")).get("final_usage"))
        if final:
            quality_coverage["final_usage_measured_attempts"]+=1
            for k in ("selected","used"):
                if type(final.get(k)) is int:final_usage[k]+=final[k]
            if type(final.get("case_ready")) is bool:
                final_usage["case_measured_attempts"]+=1
                final_usage["case_ready_attempts"]+=int(final["case_ready"])
        collection=obj(obj(q.get("metrics")).get("collection"))
        if collection:quality_coverage["collection_measured_attempts"]+=1
        for k,v in collection.items():
            if type(v) is int:funnel[k]+=v
        for prior in records(q.get("previous_topics")):
            for k,v in obj(prior.get("collection")).items():
                if type(v) is int:funnel[k]+=v
        for d in records(q.get("diagnostics")):
            for code,count in obj(d.get("reasons")).items():
                if type(count) is int:diagnostics[(cat,d.get("stage") or "unknown",code)]+=count
    for day,row in publications.items():
        cat=current[day].get("main_category","unknown");by_category[cat]["publications"]+=1
        q=row["source_quality"]
        # A historical diversity-only warning is not a quality failure.
        codes={w.get("code") for w in records(q.get("warnings"))}
        result=q.get("result","unknown")
        if codes=={"source_language_group_missing"} and result=="PASS_WITH_WARNINGS":result="PASS"
        catalog_quality[result]+=1;strict_quality[q.get("strict_result") or "unknown"]+=1
        case_ready=obj(obj(q.get("metrics")).get("final_usage")).get("case_ready")
        if type(case_ready) is bool:
            by_category[cat]["publications_with_case_measurement"]+=1
            by_category[cat]["publications_with_case"]+=int(case_ready)
    op={"unique_attempts":len(in_period),"outcomes":dict(outcomes),"success_by_kind":dict(success_class),
        "attempts_by_kind_slot_event":rows(operation_groups,("kind","slot","event")),
        "outcomes_by_kind_slot":rows(operation_outcomes,("kind","slot","status")),
        "failure_matrix":rows(blocked_by_kind,("kind","stage","code")),
        "failed_attempt_target_dates":dict(failed_targets),
        "unassigned_operation_dates":unassigned,"ambiguous_attempt_identity_records":len(ambiguous),
        "date_basis":dict(date_bases),"closed_calendar_days":len(closed),
        "open_or_future_dates":pending,"daily_audit_days":len(set(audit_by_day)&closed),
        "closed_catalog_publications":len(set(current)&closed),
        "closed_catalog_publication_rate_pct":ratio(len(set(current)&closed),len(closed)),
        "verified_on_time_publication_rate_pct":ratio(timing_counts["pages_verified_on_time"],len(closed)),
        "verified_late_main_push_rate_pct":ratio(timing_counts["main_pushed_late"],len(closed)),
        "late_main_record_rate_pct":ratio(timing_counts["main_record_late"],len(closed)),
        "first_verified_late_rate_pct":ratio(timing_counts["pages_first_verified_late"],len(closed)),
        "publication_timing":dict(timing_counts),"publication_timing_by_date":timing}
    source={"coverage":dict(quality_coverage),"publication_quality":dict(catalog_quality),"original_strict_publication_quality":dict(strict_quality),"final_usage_attempt_totals":dict(final_usage),
            "funnel_attempt_totals":dict(funnel),"warning_matrix":rows(warnings,("category","stage","code","action")),
            "diagnostic_matrix":rows(diagnostics,("category","stage","code")),
            "observed_attempt_failure_matrix":rows(observed_failures,("stage","code")),
            "language_diversity":dict(diversity)}
    cost={"coverage":dict(cost_coverage),"totals_from_measured_attempts":dict(usage_totals),
          "tokens_by_stage":dict(tokens_by_stage),"measured_attempts_by_stage":dict(measured_by_stage),
          "requests_from_all_available_logs":all_recorded_requests if request_count_observed else None,
          "attempts_with_recorded_request_count":request_count_observed,
          "measured_attempt_rate_pct":ratio(cost_coverage["measured_attempts"],cost_coverage["measured_attempts"]+cost_coverage["unmeasured_attempts"])}
    # Keep established top-level fields for existing consumers, while the three
    # explicit KPI sections define the authoritative denominators.
    return {"period":{"start":start,"end":end},"calendar_days":len(dates),
            "actual_publications":len(current),"observation_publications":len(publications),
            "missing_dates":sorted(dates-set(current)),"publication_quality":dict(catalog_quality),
            "unique_attempt_logs":len(in_period),"attempt_outcomes":dict(outcomes),
            "source_funnel_attempt_totals":dict(funnel),"api_totals_from_available_logs":dict(usage_totals),
            "api_tokens_by_stage":dict(tokens_by_stage),"category":{k:dict(v) for k,v in sorted(by_category.items())},
            "warning_matrix":source["warning_matrix"],"language_diversity":dict(diversity),
            "diagnostic_matrix":source["diagnostic_matrix"],"blocked_matrix":rows(failures,("stage","code")),
            "operation_kpi":op,"source_quality_kpi":source,"cost_kpi":cost,
            "milestones":{str(n):len(publications)>=n for n in (5,10,20)}}

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--start",required=True);p.add_argument("--end",required=True)
    p.add_argument("--as-of",help="KST date of calculation; only earlier dates have closed deadlines")
    p.add_argument("--history",default="public/generation-history.json")
    p.add_argument("--catalog",default="public/reports.json")
    p.add_argument("--operation-history",action="append",default=[],help="Trusted public operation-history JSON fallback; repeatable")
    p.add_argument("--daily-audit",action="append",default=[],help="Trusted day.json deadline audit; repeatable")
    p.add_argument("operation_logs",nargs="*",help="Raw verified attempt.json and/or arrays")
    a=p.parse_args()
    def read(path):return json.loads(Path(path).read_text(encoding="utf-8"))
    attempts=[r for path in a.operation_history+a.operation_logs for r in records(read(path))]
    audits=[r for path in a.daily_audit for r in records(read(path))]
    print(json.dumps(summarize(read(a.history),read(a.catalog),attempts,a.start,a.end,daily_audits=audits,as_of=a.as_of),ensure_ascii=False,indent=2))

if __name__=="__main__":main()
