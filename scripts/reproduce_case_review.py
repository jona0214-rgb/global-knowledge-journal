"""No-model replay of previous public originals using specific-case proof fixtures.
Human-specified regression verdicts are inputs (not real LLM classification).
"""
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
import json,re
from report_pipeline.source_documents import retrieve_document, EvidenceError
from report_pipeline.source_registry import reuse_entry
from report_pipeline.case_reassessment import CaseReviewPacket, new_budget, pick_documents, ANCHORS, LITERALS
from report_pipeline.case_evidence import has_case
from report_pipeline.cache_url import normalize_cache_url

ROOT=Path(__file__).resolve().parents[1]
FIXTURE=ROOT/"tests/fixtures/qualified_case_candidates_20261229.json"
TOPIC="습지 생태계의 구조와 기능: 인류와 자연이 공존하는 지속가능한 공간"
def reread(r):
    try:
        fresh=retrieve_document({"url":r["url"],"title":""})
        matched=reuse_entry(r,fresh)
        return r,matched,"exact_revalidated" if matched else "identity_or_original_changed"
    except Exception as exc:
        return r,None,str(exc) if isinstance(exc,EvidenceError) else type(exc).__name__

def fixture_row(p):
    def find(pattern,exclude=""):
        for pid,t in p["passages"]:
            m=re.search(pattern,t,re.I)
            if m and pid!=exclude:return pid,m.group()
        return "",""
    title=p["title"]
    if "Whychus Creek" in title:
        name="Whychus Creek";kind="primary_research"
        origin=next((v for vals in p["authors"].values() for v in vals if "krivtsov" in v.casefold()),"Vladimir Krivtsov")
        ca,target=find(r"Whychus Creek")
        pid,period=find(r"2012 and 2016|August 2018|2018|2016")
        org,_=find(r"(?:we|our study|this study)\s+(?:conducted|collected|observed|established|recorded|measured|used)")
        action_id,action=find(r"combined pre- and post-restoration vegetation surveys|resurveyed the reach|conducted detailed floristic observations|established focal plant community study areas|recorded all plant species observed|collected data|applied comparative statistical analyses|carried out|field campaign")
        det,outcome=find(r"species richness and structural diversity increased significantly|increased significantly|improved markedly|recorded all plant species observed|were recorded|observed differences|results documented|were observed|were detected|were found")
        met,_=find(r"transects|quadrats|sampling|field campaign",det)
        res,_=find(r"were recorded|results|recorded all plant species observed",met)
        if not org:org=action_id
        actor_id,_=find(re.escape(origin))
        actor_id=actor_id or action_id
    elif "Prime Hook" in title:
        name="Prime Hook National Wildlife Refuge";kind=p["prior_kind"];origin=p["publisher"]
        ca,target=find(r"Prime Hook National Wildlife Refuge")
        pid,period=find(r"2016")
        action_id,action=find(r"completed in 2016|restoration repaired breached marshes")
        org,_=find(r"completed in 2016|restoration repaired|restoration effort")
        det,outcome=find(r"created additional habitat|tidal marsh were restored|completed in 2016")
        actor_id,_=find(r"U\.S\. Fish (?:&|and) Wildlife Service");actor_id=actor_id or action_id
        met=res=""
    elif "Kissimmee" in title:
        name="Kissimmee River";kind=p["prior_kind"];origin=p["publisher"]
        ca,target=find(r"Kissimmee River")
        pid,period=find(r"July 2021|2021|1999")
        action_id,action=find(r"construction for the Kissimmee River Restoration Project began|continuous water flow has been re-established|re-established to 24 miles")
        org,_=find(r"partnership|worked together|South Florida Water Management District")
        det,outcome=find(r"continuous water flow has been re-established|seasonal rains and flows now inundate")
        actor_id,_=find(r"South Florida Water Management District");actor_id=actor_id or action_id
        met=res=""
    else:return context_row(p)
    checks={"case":ca,"origin":org,"detail":det,"time":pid,"actor":actor_id,"action":action_id,"target_literal":target,"period_literal":period,"action_literal":action,"outcome_literal":outcome}
    if kind=="primary_research":checks.update(method=met,result=res)
    if not all(checks.values()):
        print("Human fixture missing fields: "+json.dumps({"title":title,"missing":[k for k,v in checks.items() if not v]},ensure_ascii=False))
        return None
    return dict(kind=kind,role="firsthand",name=name,origin=origin,reason="case_confirmed",scope="specific_actual",
        time_basis="period",action_status="completed",actor=origin,target=target,period=period,action=action,outcome=outcome,
        case_id=ca,origin_id=org,detail_id=det,actor_id=actor_id,target_id=ca,period_id=pid,action_id=action_id,methods_id=met,results_id=res)

def context_row(p):
    return {"kind":p["prior_kind"],"role":"context","name":"","origin":"","reason":"insufficient_case",
        "scope":"insufficient_case","time_basis":"","action_status":"",**{k:"" for k in LITERALS},**{k:"" for k in ANCHORS}}

def adversarial_overview(p):
    # Deliberate false-positive regression: recreate the previous generic name,
    # mark it as specific and populate IDs with actual passages. Must reject.
    pid=p["passages"][0][0]
    return dict(kind=p["prior_kind"],role="firsthand",name="습지연구",origin="국립생태원",reason="case_confirmed",
        scope="specific_actual",time_basis="period",action_status="completed",actor="국립생태원",target="내륙습지",
        period="2026",action="조사",outcome="관리",**{k:pid if k not in {"methods_id","results_id"} else "" for k in ANCHORS})

if __name__=="__main__":
    rows=json.loads(FIXTURE.read_text())["entries"]
    with ThreadPoolExecutor(max_workers=4) as pool:results=list(pool.map(reread,rows))
    docs=[]
    for r,d,why in results:
        print("Prior cache original re-read: "+json.dumps({"url":r["url"],"status":why},ensure_ascii=False))
        if d:docs.append(d)
    p=CaseReviewPacket(pick_documents(docs,new_budget()),TOPIC)
    verdict={};missing=[]
    for k,item in p.packet.items():
        result=fixture_row(item)
        if result is None:missing.append(item["title"]);result=context_row(item)
        verdict[k]=result
    changes,reasons=p.evaluate({"sources":verdict})
    print("Specific case packet reproduction: "+json.dumps({"previous_candidates":len(results),"exact_revalidated":len(docs),
        "review_candidates":len(p.packet),"passage_chars":p.chars,"missing_required_signals":missing,"fixture_decisions":reasons,
        "fixture_upgrades":[{"url":d["url"],"kind":d["kind"],"case":d["case_evidence"]} for d in changes],
        "note":"Human-specified regression verdicts on actual reread originals; no model call."},ensure_ascii=False))
    negative=next((d for d in docs if d["url"].endswith("menuNo=200248")),None)
    neg_rejected=False
    if negative:
        q=CaseReviewPacket([negative],TOPIC)
        if q.packet:
            neg,why=q.evaluate({"sources":{"source_1":adversarial_overview(q.packet["source_1"])}})
            neg_rejected=not neg
            print("Actual generic programme negative fixture: "+json.dumps({"url":negative["url"],"rejected":neg_rejected,"reasons":why},ensure_ascii=False))
    if not has_case(changes) or not neg_rejected:
        print("Replay incomplete or failed: no claim of semantic-model success.")
        raise SystemExit(1)
