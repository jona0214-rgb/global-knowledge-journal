"""Validate exported labels against trusted review manifests and aggregate locally.

No API calls, no repository or report modifications, and no learning/override.
"""
from __future__ import annotations

import argparse
from collections import Counter
from datetime import datetime
import json
from pathlib import Path

from report_pipeline.human_review import SCHEMA, VERDICTS, TYPES, SEVERITIES, ACTIONS, FIELDS

def timestamp(value):
    if not isinstance(value,str):
        raise ValueError("invalid review timestamp")
    dt=datetime.fromisoformat(value.replace("Z","+00:00"))
    if dt.tzinfo is None:
        raise ValueError("review timestamp missing timezone")
    return dt

def expected(case):
    return {"case_id":case["case_id"],"field":case.get("field",""),"stage":case["stage"],
            "claim":case.get("claim",""),"ai_status":case.get("ai_status",""),
            "system_status":case["status"],"reason_code":case["reason_code"],
            "source_keys":case.get("source_keys",[]),
            "selected_passage_ids":case.get("evidence",{}).get("selected_passage_ids",[])}

def validate_human(human):
    if not isinstance(human,dict) or set(human)!=FIELDS:
        raise ValueError("invalid human fields")
    for field,opts in (("verdict",VERDICTS),("error_type",TYPES),("severity",SEVERITIES),("action",ACTIONS)):
        if human[field] not in ("",*opts):
            raise ValueError("invalid label "+field)
    for field,n in (("comment",4000),("suggested_text",8000)):
        if not isinstance(human[field],str) or len(human[field])>n:
            raise ValueError("invalid review text "+field)
    timestamp(human["reviewed_at"])
    return human.copy()

def summarize(manifests,exports):
    packs={}
    for p in manifests:
        if p.get("schema")!=SCHEMA or not isinstance(p.get("cases"),list):
            raise ValueError("invalid trusted manifest")
        if p["packet_id"] in packs:
            old=packs[p["packet_id"]]
            if (old["run_id"],old["run_attempt"],[expected(c) for c in old["cases"]])!=(p["run_id"],p["run_attempt"],[expected(c) for c in p["cases"]]):
                raise ValueError("conflicting manifest")
        packs[p["packet_id"]]=p
    history={}
    for e in exports:
        p=packs.get(e.get("packet_id"))
        if not p or e.get("schema")!="journal-human-labels-v1" or (e.get("run_id"),e.get("run_attempt"))!=(p["run_id"],p["run_attempt"]):
            raise ValueError("unmatched run or review manifest")
        timestamp(e["exported_at"])
        cases={c["case_id"]:c for c in p["cases"]}
        if len(cases)!=len(p["cases"]) or not isinstance(e.get("labels"),list):
            raise ValueError("duplicate manifest case or invalid export")
        seen=set()
        for r in e["labels"]:
            cid=r.get("case_id")
            if cid in seen or cid not in cases:raise ValueError("duplicate or unknown label")
            seen.add(cid)
            if {k:v for k,v in r.items() if k!="human"}!=expected(cases[cid]):
                raise ValueError("changed immutable AI record")
            h=validate_human(r.get("human"))
            key=(p["packet_id"],cid)
            revs=history.setdefault(key,{})
            at=timestamp(h["reviewed_at"]).isoformat()
            if at in revs and revs[at]!=h:
                raise ValueError("conflicting revisions at same timestamp")
            revs[at]=h
    counts=Counter();types=Counter();actions=Counter();matrix=Counter();reviewed=[]
    per_source=Counter();severity=Counter();model_matrix=Counter()
    revision_count=0
    for (pid,cid),revs in sorted(history.items()):
        ordered=sorted(revs,key=timestamp); revision_count+=len(ordered)
        h=revs[ordered[-1]]
        if not h["verdict"]:continue
        p=packs[pid];case=next(c for c in p["cases"] if c["case_id"]==cid)
        counts[h["verdict"]]+=1
        if h["error_type"]:types[h["error_type"]]+=1
        if h["action"]:actions[h["action"]]+=1
        if h["severity"]:severity[h["severity"]]+=1
        for k in case.get("source_keys",[]):per_source[k]+=1
        # Only substantive supported/rejected units are used in the agreement
        # matrix. Warning, budget, schema/repair/operation records are separate.
        ai=case["status"]
        human=h["verdict"]
        if ai in ("supported","rejected") and case.get("classification")=="semantic" and human in ("PASS","PASS_WITH_WARNING","FAIL"):
            matrix[(ai,"acceptable" if human!="FAIL" else "error")]+=1
        if ai in ("supported","rejected") and case.get("classification")=="semantic" and case.get("ai_status") in ("supported","pass","revise","unsupported") and human in ("PASS","PASS_WITH_WARNING","FAIL"):
            model="supported" if case["ai_status"] in ("supported","pass") else "rejected"
            model_matrix[(model,"acceptable" if human!="FAIL" else "error")]+=1
        reviewed.append({"packet_id":pid,"run_id":p["run_id"],"case_id":cid,"field":case.get("field",""),
                         "stage":case["stage"],"reason_code":case["reason_code"],
                         "system_status":case["status"],"human":h,"revisions":[revs[a] for a in ordered]})
    def agreement(m):
        a=m["rejected","acceptable"];b=m["rejected","error"];c=m["supported","acceptable"];d=m["supported","error"]
        return {"rejected_but_acceptable":a,"rejected_and_error":b,
                "supported_and_acceptable":c,"supported_but_error":d,
                "overblocking_pct_of_reviewed_rejections":round(100*a/(a+b),2) if a+b else None,
                "missed_error_pct_of_reviewed_supports":round(100*d/(c+d),2) if c+d else None,
                "sample_only":True}
    return {"manifest_count":len(packs),"reviewable_cases":sum(len(p["cases"]) for p in packs.values()),
            "labeled_cases":sum(counts.values()),"label_revisions":revision_count,"verdicts":dict(counts),
            "error_types":dict(types),"severity":dict(severity),"actions":dict(actions),
            "agreement_pipeline":agreement(matrix),"agreement_model":agreement(model_matrix),
            "cases":reviewed}

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--manifest",action="append",required=True)
    p.add_argument("--labels",action="append",required=True)
    p.add_argument("--out",type=Path,required=True,help="Private local output, not repository/public")
    args=p.parse_args()
    read=lambda names:[json.loads(Path(n).read_text(encoding="utf-8")) for n in names]
    result=summarize(read(args.manifest),read(args.labels))
    args.out.write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding="utf-8")
    print("Human review summary:",result["labeled_cases"],"labeled cases;",result["label_revisions"],"revisions")

if __name__=="__main__":
    main()
