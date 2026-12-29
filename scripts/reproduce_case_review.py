"""Re-read four prior public originals and exercise human-specified case fixtures.

No OpenAI, no search, no production cache or publication. The human-checked semantic
labels are regression inputs, not predictions by the revised automated reviewer.
Only byte/identity/anchor matched originals may reuse the previous qualification.
"""
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
import json
import re
from report_pipeline.source_documents import retrieve_document, EvidenceError
from report_pipeline.source_registry import reuse_entry
from report_pipeline.case_reassessment import CaseReviewPacket, new_budget, pick_documents
from report_pipeline.case_evidence import has_case
from report_pipeline.cache_url import normalize_cache_url

ROOT=Path(__file__).resolve().parents[1]
FIXTURE=ROOT/"tests/fixtures/qualified_case_candidates_20261229.json"
TOPIC="습지 생태계의 구조와 기능: 인류와 자연이 공존하는 지속가능한 공간"
def reread(r):
    try:
        current=retrieve_document({"url":r["url"],"title":""})
        matched=reuse_entry(r,current)
        return r,matched,"exact_revalidated" if matched else "identity_or_original_changed"
    except Exception as exc:
        return r,None,str(exc) if isinstance(exc,EvidenceError) else type(exc).__name__

def fixture_row(p):
    def anchor(pattern,exclude=None):
        return next((pid for pid,t in p["passages"] if pid!=exclude and re.search(pattern,t,re.I)),"")
    title=p["title"]
    if "Whychus Creek" in title:
        name,origin,kind="Whychus Creek","Vladimir Krivtsov","primary_research"
        ca=anchor(r"Whychus Creek.*(?:restoration|study)|(?:restoration|study).*Whychus Creek")
        org=anchor(r"\b(?:we|our|study|researchers)\b.*(?:conducted|collected|observed|measured|sampling|transects|quadrats)")
        det=anchor(r"\b(?:results|recorded|observed|found|revealed|collected|conducted)\b")
        met=anchor(r"\b(?:sampling|transects|quadrats|field campaign|measured|methods)\b")
        res=anchor(r"\b(?:results|recorded|observed|found|revealed)\b",met)
    elif "Prime Hook" in title:
        name,origin,kind="Prime Hook National Wildlife Refuge",p["publisher"],p["prior_kind"]
        ca=anchor(r"Prime Hook.*(?:restoration|marsh)|(?:restoration|marsh).*Prime Hook")
        org=anchor(r"completed in 2016|restoration repaired|project was|restoration effort")
        det=anchor(r"restor(?:ed|ation).*marsh|marsh.*restor(?:ed|ation)|completed in 2016")
        met=res=""
    elif "Kissimmee" in title:
        name,origin,kind="Kissimmee River",p["publisher"],p["prior_kind"]
        ca=anchor(r"Kissimmee River.*(?:restoration|project)|(?:restoration|project).*Kissimmee River")
        org=anchor(r"partnership|worked together|hosted|South Florida Water Management District")
        det=anchor(r"construction.*(?:began|complete)|backfill|restores|restored|re-established")
        met=res=""
    else:
        return {"kind":p["prior_kind"],"role":"context","name":"","origin":"","reason":"no_actual_case",
                "case_id":"","origin_id":"","detail_id":"","methods_id":"","results_id":""}
    if not all((ca,org,det)) or (kind=="primary_research" and not all((met,res))):return None
    return {"kind":kind,"role":"firsthand","name":name,"origin":origin,"reason":"case_confirmed",
            "case_id":ca,"origin_id":org,"detail_id":det,"methods_id":met,"results_id":res}

if __name__=="__main__":
    rows=json.loads(FIXTURE.read_text())["entries"]
    with ThreadPoolExecutor(max_workers=4) as pool:results=list(pool.map(reread,rows))
    docs=[]
    for r,d,why in results:
        print("Prior cache original re-read: "+json.dumps({"url":r["url"],"status":why},ensure_ascii=False))
        if d:docs.append(d)
    selected=pick_documents(docs,new_budget())
    p=CaseReviewPacket(selected,TOPIC)
    rows={};missing=[]
    for k,item in p.packet.items():
        result=fixture_row(item)
        if result is None:
            missing.append(item["title"])
            rows[k]={"kind":item["prior_kind"],"role":"context","name":"","origin":"","reason":"insufficient_case",
                     "case_id":"","origin_id":"","detail_id":"","methods_id":"","results_id":""}
        else:rows[k]=result
    changes=[];reasons={}
    if set(rows)==set(p.packet):
        changes,reasons=p.evaluate({"sources":rows})
    print("Case packet reproduction: "+json.dumps({"previous_candidates":len(results),"exact_revalidated":len(docs),"review_candidates":len(p.packet),
        "passage_chars":p.chars,"missing_required_signals":missing,"fixture_decisions":reasons,
        "fixture_upgrades":[{"url":d["url"],"kind":d["kind"],"case":d["case_evidence"]} for d in changes],
        "note":"Human-specified regression verdicts on actual reread source passages; no model call."},ensure_ascii=False))
    route_urls=[
      "https://www.nie.re.kr/nie/bbs/BMSR00029/view.do?boardId=695966857&menuNo=200098",
      "https://www.kci.go.kr/kciportal/landing/article.kci?arti_id=ART003143704",
      "https://www.kci.go.kr/kciportal/ci/sereArticleSearch/ciSereArtiView.kci?sereArticleSearchBean.artiId=ART003143704",
      "https://www.thebk.co.kr/news/articleView.html?idxno=307105"]
    for url in route_urls:
        safe,reason=normalize_cache_url(url)
        print("Cache route fixture: "+json.dumps({"url":url,"accepted":safe==url,"reason":reason}))
    if not has_case(changes):
        print("Case replay did not establish a valid human fixture. Model trial must not be inferred.")
        raise SystemExit(1)
