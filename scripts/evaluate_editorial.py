"""Read-only historical baseline and offline paired comparison. Never publish or call an API."""
import argparse
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import random
from report_pipeline.editorial_quality import body_paragraphs, compare, diagnostics

ROOT = Path(__file__).resolve().parents[1]
SET = ROOT / "experiments/editorial-quality"
def load(p): return json.loads(p.read_text(encoding="utf-8"))
def dump(p, obj):
    p.write_text(json.dumps(obj, ensure_ascii=False, indent=2)+"\n", encoding="utf-8")

def apply_trial(report, trial):
    revised = deepcopy(report)
    revisions = trial["sections"]
    if not set(revisions) <= {s["id"] for s in report["sections"]}:
        raise ValueError("Unknown section")
    revised["abstract"] = trial["abstract"]
    for section in revised["sections"]:
        if section["id"] in revisions:
            section["body"] = revisions[section["id"]]
    # Historical source links retained as context, but evidence/claim IDs from A are not valid for B.
    revised.pop("claim_citations", None)
    return revised

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--out", type=Path, required=True, help="new experimental output directory, outside publication paths")
    p.add_argument("--render-html", action="store_true")
    args=p.parse_args()
    out=args.out.resolve()
    if any(out.is_relative_to(ROOT/d) for d in ("outputs","public","reports","data","templates")):
        p.error("Publication/data paths forbidden")
    if out.exists(): p.error("Output directory must not exist")
    out.mkdir(parents=True)
    baseline=[]
    sources={}
    for date in load(SET/"baseline_dates.json"):
        paths=list((ROOT/"outputs").glob(date+"*_Report.json"))
        if len(paths)!=1: raise ValueError(f"{date}: expected one report")
        path=paths[0]
        report=load(path)
        sources[date]=(path,report)
        baseline.append({"date":date,"title":report["title"],"category":report["category"]["main"],
                         "sha256":hashlib.sha256(path.read_bytes()).hexdigest(),
                         "metrics":diagnostics(body_paragraphs(report))})
    pairs=[]; blind=[]; key=[]
    for index,trial in enumerate(load(SET/"trial_revisions.json"),1):
        path,a=sources[trial["date"]]
        b=apply_trial(a,trial)
        ids=set(trial["sections"])
        pa=[a["abstract"]]+body_paragraphs(a,ids)
        pb=[b["abstract"]]+body_paragraphs(b,ids)
        pair={"date":trial["date"],"title":a["title"],"edited_sections":sorted(ids),
              "excerpt":compare(pa,pb),"entire_body":compare(body_paragraphs(a),body_paragraphs(b)),
              "source_list_unchanged":a["sources"]==b["sources"],"review_status":"manual editorial trial; fresh semantic/source evaluation pending"}
        pairs.append(pair)
        # Both versions are presented with identical topic and source list. Labels randomized reproducibly.
        ordered=[("original",pa),("edited",pb)]
        random.Random(20261228+index).shuffle(ordered)
        blind.append({"pair_id":index,"title":a["title"],"scope":"abstract and sections "+", ".join(sorted(ids)),
                      "sources":a["sources"],"X":ordered[0][1],"Y":ordered[1][1]})
        key.append({"pair_id":index,"X":ordered[0][0],"Y":ordered[1][0]})
        dump(out/f"{trial['date']}-A.json",a)
        dump(out/f"{trial['date']}-B.json",b)
        if args.render_html:
            from run_daily_report import render_html
            for label,report in (("A",a),("B",b)):
                html=out/f"{trial['date']}-{label}.html"
                render_html(report,html)
                text=html.read_text(encoding="utf-8")
                label_html='<div style="padding:12px;background:#fff3cd;color:#473800;text-align:center">편집 실험용 / '+label+' · 출처 재검증 및 발행 전 상태</div>'
                import re
                text=re.sub(r"(<body[^>]*>)",lambda m:m.group(1)+label_html,text,count=1)
                html.write_text(text,encoding="utf-8")
    dump(out/"metrics.json",{"baseline":baseline,"pairs":pairs,"factual_review":"not performed","live_api_used":False})
    dump(out/"blind_pairs.json",{"rubric":load(SET/"rubric.json"),"pairs":blind})
    # Explicit reversed order pack; independent evaluator should see one pack at a time.
    dump(out/"blind_pairs_reversed.json",{"rubric":load(SET/"rubric.json"),"pairs":[{**pair,"X":pair["Y"],"Y":pair["X"]} for pair in blind]})
    dump(out/"blind_key.json",{"first":key,"reversed":[{**pair,"X":pair["Y"],"Y":pair["X"]} for pair in key]})
    print(f"Baseline {len(baseline)} reports; {len(pairs)} matched editorial excerpts; no API/publishing.")

if __name__=="__main__": main()
