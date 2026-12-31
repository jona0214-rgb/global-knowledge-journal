"""Read-only actual originals + public metadata discovery, never OpenAI.
KCI alias pair was observed in source-only run 52896628777. The verified
public record identity is tested across independently fetched portal views.
"""
from __future__ import annotations
import json
from urllib.parse import urlsplit
from report_pipeline.source_documents import retrieve_document,retrieve_candidates,unique_documents
from report_pipeline.work_identity import work_keys,kci_key,candidate_keys
from report_pipeline.official_sources import official_candidates,official_guidance,CATEGORY_GUIDES
from report_pipeline.document_identity import publisher_proof
from report_pipeline.external_discovery import loc_candidates,crossref_candidates
from report_pipeline.source_evidence import EvidenceError

A="https://www.kci.go.kr/kciportal/landing/article.kci?arti_id=ART001676835"
B="https://www.kci.go.kr/kciportal/ci/sereArticleSearch/ciSereArtiView.kci?sereArticleSearchBean.artiId=ART001676835"

def read(c):
    try:
        d=retrieve_document(c)
        proof,error=publisher_proof(d)
        print("REAL WORK ORIGINAL: "+json.dumps({"host":urlsplit(c['url']).hostname,"title":d['title'],"document_sha256":d['document_sha256'],"work_identity_keys":list(work_keys(d)),"publisher_method":proof.get('method') if proof else None,"publisher_error":error},ensure_ascii=False))
        return d
    except Exception as exc:
        print("REAL WORK ORIGINAL UNAVAILABLE: "+json.dumps({"host":urlsplit(c['url']).hostname,"type":type(exc).__name__,"stage":getattr(exc,'stage','original_retrieval'),"reason":str(exc) if isinstance(exc,EvidenceError) else type(exc).__name__}))
        return None


def main():
    assert kci_key(A)==kci_key(B)=="kci:ART001676835"
    # Independently retrieve BOTH URLs to verify bodies differ but their
    # public article identity is one work (not two qualified sources).
    pairs=[read({'url':u,'title':''}) for u in (A,B)]
    if all(pairs):
        assert len(unique_documents(pairs))==1
        print("REAL KCI DUPLICATE: "+json.dumps({"read":2,"distinct_works":1,"different_extract_hashes":pairs[0]['document_sha256']!=pairs[1]['document_sha256'],"stable_id":kci_key(A)}))
    else:
        print("REAL KCI DUPLICATE: "+json.dumps({"read":sum(d is not None for d in pairs),"distinct_works":len(unique_documents([d for d in pairs if d])),"stable_id":kci_key(A),"both_originals_retrieved":False}))
    # Exact provider identifier grouping: one successful read; only access
    # fail opens the second alias, and qualification must still occur later.
    outcomes=[];grouped=retrieve_candidates([{'url':A,'title':''},{'url':B,'title':''}],require_minimum=False,outcomes=outcomes)
    print("REAL KCI ALIAS QUEUE: "+json.dumps({"unique":len(grouped),"decisions":[o['status'] for o in outcomes]}))
    assert len(grouped)<=1
    print("OFFICIAL DOMAIN GUIDES: "+json.dumps({"categories":len(CATEGORY_GUIDES),"language_guides":sum(bool(official_guidance(cat,l)['domains']) for cat in CATEGORY_GUIDES for l in ('ko','en'))}))
    leads=official_candidates('웹 아카이빙과 디지털 기억','언어·미디어·지식')
    assert leads
    # Verify original accessible and issuer metadata where possible. These are
    # candidate original reads, NOT paid AI qualification or case certification.
    official=retrieve_candidates(leads[:5],require_minimum=False)
    print("REAL OFFICIAL CANDIDATES: "+json.dumps([{"title":d['title'],"host":urlsplit(d['document_url']).hostname,"identity_method":(publisher_proof(d)[0] or {}).get('method'),"work_keys":list(work_keys(d))} for d in official],ensure_ascii=False))
    print("REAL OFFICIAL SUMMARY: "+json.dumps({"attempted":5,"read_distinct":len(official),"publisher_identified":sum(bool(publisher_proof(d)[0]) for d in official)}))
    # Public metadata API transport checks; never treat results as originals.
    for provider,func,query in [('loc_collections',loc_candidates,'web archiving'),('crossref',crossref_candidates,'web archiving digital preservation')]:
        try:
            candidates=func(query,limit=4)
            print("REAL METADATA ROUTE: "+json.dumps({"provider":provider,"candidates":len(candidates),"https_locations":sum(d['url'].startswith('https://') for d in candidates),"direct_original_locations":sum(d.get('discovery')=='crossref_original_location' for d in candidates),"distinct_expected_dois":len({d['expected_doi'] for d in candidates if d.get('expected_doi')})}))
            if provider=='crossref' and candidates:
                results=retrieve_candidates(candidates[:6],require_minimum=False)
                print("REAL CROSSREF ORIGINALS: "+json.dumps({"allocated":min(6,len(candidates)),"read":len(results),"verified_doi":sum(bool(d.get('doi_check',{}).get('doi')) for d in results)}))
        except Exception as exc:
            print("REAL METADATA ROUTE UNAVAILABLE: "+json.dumps({"provider":provider,"type":type(exc).__name__,"reason":str(exc) if isinstance(exc,EvidenceError) else type(exc).__name__}))
    # No main branch writes, no paid API, no source grade or report implied.
    print("SOURCE ROUTING REPLAY COMPLETE: no paid API; actual retrieval receipts only")

if __name__=='__main__':main()
