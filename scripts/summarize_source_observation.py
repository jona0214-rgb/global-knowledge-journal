"""Read-only KPI summary of actual observation-mode publications and operation logs."""
import argparse
from collections import Counter,defaultdict
from datetime import date,timedelta
import json
from pathlib import Path

MODE="observation_v1"

def summarize(history,catalog,attempts,start,end):
    first,last=date.fromisoformat(start),date.fromisoformat(end)
    if last<first:raise ValueError("invalid day range")
    dates={(first+timedelta(days=i)).isoformat() for i in range((last-first).days+1)}
    current={r["date"]:r for r in catalog if r.get("date") in dates and r.get("status")=="published_api"}
    # Report dates are unique in catalog; retry operations are NOT publication samples.
    publications={r["date"]:r for r in history if r.get("date") in current and r.get("source_quality",{}).get("mode")==MODE}
    unique={}
    for row in attempts:
        if row.get("kind")!="generation" or row.get("source_quality",{}).get("mode")!=MODE:continue
        day=row.get("selected_date") or row.get("scheduled_date")
        if day not in dates or not row.get("run_id"):continue
        key=(row["run_id"],row.get("run_attempt"))
        unique[key]=row
    by_category=defaultdict(Counter);warnings=Counter();diagnostics=Counter();outcomes=Counter();failures=Counter()
    funnel=Counter();tokens_by_stage=Counter();token_totals=Counter();diversity=Counter()
    for row in unique.values():
        q=row["source_quality"];cat=row.get("category") or "unknown"
        state=row.get("status") or "unknown";outcomes[state]+=1
        by_category[cat]["attempts"]+=1
        if state in {"failed","cancelled"}:
            failures[(row.get("failure_stage","unknown"),row.get("reason_code","unknown"))]+=1
            by_category[cat]["blocked"]+=1
        for w in q.get("warnings",[]):
            if w.get("code")=="source_language_group_missing":
                diversity["legacy_single_language_observation"]+=1
                continue
            warnings[(cat,w["stage"],w["code"],w["action"])]+=1
        languages=q.get("metrics",{}).get("language_diversity",{})
        if languages:
            diversity["measured_attempts"]+=1
            diversity["korean_selected"]+=languages.get("korean",0)
            diversity["foreign_selected"]+=languages.get("foreign",0)
            diversity["unknown_selected"]+=languages.get("unknown",0)
            diversity["with_foreign"]+=int(languages.get("foreign",0)>0)
        for d in q.get("diagnostics",[]):
            for code,count in d.get("reasons",{}).items():
                diagnostics[(cat,d["stage"],code)]+=count
        for k,v in q.get("metrics",{}).get("collection",{}).items():
            if type(v) is int:funnel[k]+=v
        for prior in q.get("previous_topics",[]):
            for k,v in prior.get("collection",{}).items():
                if type(v) is int:funnel[k]+=v
        usage=row.get("api_usage",{})
        aggregate=usage.get("total",usage.get("totals",{}))
        if isinstance(aggregate,dict):
            for k in ("requests","input_tokens","output_tokens","total_tokens"):
                if type(aggregate.get(k)) is int:token_totals[k]+=aggregate[k]
        stage_rows=usage.get("stages",{})
        if isinstance(stage_rows,dict):
            for stage,stats in stage_rows.items():
                if isinstance(stats,dict) and type(stats.get("total_tokens")) is int:tokens_by_stage[stage]+=stats["total_tokens"]
    statuses=Counter(r["source_quality"]["result"] for r in publications.values())
    for day,row in publications.items():
        cat=current[day].get("main_category","unknown")
        by_category[cat]["publications"]+=1
        q=row["source_quality"]
        by_category[cat]["publications_with_case"]+=int(q.get("metrics",{}).get("final_usage",{}).get("case_ready",False))
    def rows(counter,names):
        return [dict(zip(names,key))|{"count":count} for key,count in sorted(counter.items())]
    return {"period":{"start":start,"end":end},"calendar_days":len(dates),
            "actual_publications":len(current),"observation_publications":len(publications),
            "missing_dates":sorted(dates-set(current)),"publication_quality":dict(statuses),
            "unique_attempt_logs":len(unique),"attempt_outcomes":dict(outcomes),
            "source_funnel_attempt_totals":dict(funnel),"api_totals_from_available_logs":dict(token_totals),
            "api_tokens_by_stage":dict(tokens_by_stage),"category":{k:dict(v) for k,v in sorted(by_category.items())},
            "warning_matrix":rows(warnings,("category","stage","code","action")),
            "language_diversity":dict(diversity),
            "diagnostic_matrix":rows(diagnostics,("category","stage","code")),
            "blocked_matrix":rows(failures,("stage","code")),
            "milestones":{str(n):len(publications)>=n for n in (5,10,20)}}

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--start",required=True);p.add_argument("--end",required=True)
    p.add_argument("--history",default="public/generation-history.json")
    p.add_argument("--catalog",default="public/reports.json")
    p.add_argument("operation_logs",nargs="*")
    a=p.parse_args()
    def read(path):return json.loads(Path(path).read_text(encoding="utf-8"))
    print(json.dumps(summarize(read(a.history),read(a.catalog),[read(x) for x in a.operation_logs],a.start,a.end),ensure_ascii=False,indent=2))

if __name__=="__main__":main()
