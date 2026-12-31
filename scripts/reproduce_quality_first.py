"""No-paid regression using newly, exactly revalidated originals from the
existing checkpoint. Synthetic verdicts only test the code safeguards."""
from __future__ import annotations

import argparse,json
from pathlib import Path
from urllib.parse import urlsplit

from report_pipeline.source_documents import finalize_verified_documents
from report_pipeline.passage_index import PassageIndex,PassageChoices,UnsupportedEvidenceError
from report_pipeline.source_fact_cards import (
    FACETS,NAME_FIELDS,decode_cards,revalidate_cards,bind_subject_identities,reconcile_named_source_candidates,
)
from report_pipeline.claim_evidence import validate_claim_batch
from report_pipeline.claim_review_contract import numeric_candidate_ids
from report_pipeline.quantity_match import missing_quantities,quantities,supported_quantities

def run_replay(docs):
    selected=finalize_verified_documents(docs)
    idx=PassageIndex(selected)
    def source(host):return next(k for k,d in idx.documents.items() if urlsplit(d["url"]).hostname==host)
    why=source("www.mdpi.com");prime=source("www.fws.gov");kiss=source("www.sfwmd.gov")
    packet,_=idx.packet();choices=PassageChoices(idx,packet)
    def actual_alias(key,word):
        return next(a for a,(k,pid) in choices.lookup.items() if k==key and word.casefold() in idx.by_id[pid].text.casefold())
    actual=actual_alias(kiss,"Kissimmee River")
    row={**dict.fromkeys((*FACETS,*NAME_FIELDS)),"subject_scope":actual,
         "named_subject_original":"Kissimmee River","named_subject_ko":"키시미 강"}
    cards,invalid=decode_cards({kiss:row},choices,[kiss]);assert not invalid
    cards=revalidate_cards(idx,cards);bind_subject_identities(idx,cards)
    # The actual 05 section had a named Kissimmee project linked only to Prime Hook.
    report={"sections":[{"id":"05","body":["키시미 강 복원 사업의 경과를 평가한다."],"source_keys":[prime]}]}
    routes=reconcile_named_source_candidates(report,idx,cards)
    assert routes==[{"field":"section.05.0","candidate":kiss}]
    assert report["sections"][0]["source_keys"]==[prime,kiss]
    u={"id":"section.05.0.0","group":"section.05.0","text":"키시미 강 복원 사업의 경과를 평가한다.",
       "source_keys":[prime,kiss],"context":""}
    def verdict(unit,ps):
        return {"claims":[{"id":unit["id"],"kind":"fact","supported":True,"issue":"",
            "anchors":[{"source_key":p.source_key,"assertion":unit["text"],"passage":p.text} for p in ps]}]}
    # Even an artificial AI 'supported' verdict cannot use the wrong project.
    try:validate_claim_batch([u],selected,verdict(u,[idx.by_source[prime][0]]))
    except UnsupportedEvidenceError as e:assert e.code=="claim_named_source_mismatch"
    else:raise AssertionError("wrong named source accepted")
    # Reproduce numeric form from the actual report, without asserting that
    # its imprecise 'vegetation area' description was scientifically correct.
    qt="복원 2년 후 활성 하천변 구역 면적이 2.5배로 증가했다."
    qu={"id":"section.03-2.0.0","group":"section.03-2.0","text":qt,"source_keys":[why],"context":""}
    ids=numeric_candidate_ids(idx,qu)
    assert ids,"matching years and fold are not present in exact retrieved passages"
    # Choose exact passages that contain the recognized quantities, not just any numeric token.
    need=quantities(qt);ps=[]
    for pid in ids:
        p=idx.resolve(why,pid)
        if supported_quantities(p.text)&need:
            ps.append(p)
        if not missing_quantities(qt,[p.text for p in ps]):break
    assert not missing_quantities(qt,[p.text for p in ps])
    validate_claim_batch([qu],selected,verdict(qu,ps))
    bad={**qu,"text":"복원 2년 후 활성 하천변 구역 면적이 2.5%로 증가했다."}
    try:validate_claim_batch([bad],selected,verdict(bad,ps))
    except UnsupportedEvidenceError as e:assert e.code=="claim_numeric_mismatch"
    else:raise AssertionError("percent substituted for fold")
    print("QUALITY FIRST ORIGINAL REPLAY: "+json.dumps({"qualified_originals":len(docs),"selected":len(selected),
        "case_source":why,"original_numeric_equivalence":True,"wrong_unit_blocked":True,
        "named_candidate_added":True,"wrong_original_blocked":True,"paid_api_requests":0,
        "scope":"synthetic verdicts and exact revalidated passages, not independent semantic approval"}))
    return True

if __name__=="__main__":
    parser=argparse.ArgumentParser();parser.add_argument("revalidated_originals_json");args=parser.parse_args()
    run_replay(json.loads(Path(args.revalidated_originals_json).read_text(encoding="utf-8")))
