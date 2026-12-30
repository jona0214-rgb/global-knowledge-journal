"""Exact original checkpoint replay of final quality safeguards; no paid API.
A synthetic model's negative verdict simulates the semantic gate, not a
claim that a real AI has now independently adjudicated the translation."""
from __future__ import annotations
import argparse,json
from pathlib import Path
from urllib.parse import urlsplit
from report_pipeline.source_documents import finalize_verified_documents
from report_pipeline.passage_index import PassageIndex,PassageChoices,UnsupportedEvidenceError
from report_pipeline.source_fact_cards import revalidate_cards,bind_subject_identities,reconcile_named_source_candidates
from report_pipeline.claim_evidence import validate_claim_batch
from report_pipeline.final_quality import decode_quality,quality_schema,required_checks,required_bindings,REFS,CHECKS,BINDINGS

def run_replay(docs):
    selected=finalize_verified_documents(docs);idx=PassageIndex(selected)
    def source(host):return next(k for k,d in idx.documents.items() if urlsplit(d["url"]).hostname==host)
    why=source("www.mdpi.com");prime=source("www.fws.gov");kiss=source("www.sfwmd.gov")
    # Actual prior run's AI supplied zero accepted names. Recover grounded
    # title names using the actual revalidated originals, not handwritten aliases.
    cards=revalidate_cards(idx,{})
    assert all(cards[k].get("named_subject_original") and cards[k].get("name_passage_id") for k in (why,prime,kiss))
    bind_subject_identities(idx,cards)
    report={"sections":[{"id":"05","source_keys":[prime],"body":["Kissimmee 강 및 Prime Hook 사업은 복원 사례이다."]}]}
    changed=reconcile_named_source_candidates(report,idx,cards)
    assert changed==[{"field":"section.05.0","candidate":kiss}]
    u={"id":"section.05.0.0","group":"section.05.0","text":"Kissimmee 강 복원 공사는 완료됐다.","source_keys":[prime,kiss],"context":""}
    p=idx.by_source[prime][0]
    prior={"claims":[{"id":u["id"],"kind":"fact","supported":True,"issue":"",
                      "anchors":[{"source_key":prime,"assertion":u["text"],"passage":p.text}]}]}
    try:validate_claim_batch([u],selected,prior)
    except UnsupportedEvidenceError as e:assert e.code=="claim_named_source_mismatch"
    else:raise AssertionError("wrong original accepted")
    # An exact numeric anchor is not enough: actual source says riparian
    # area, not the report's erroneous translated afforestation area.
    packet,_=idx.packet(keys={why});choices=PassageChoices(idx,packet)
    ref=next(a for a,(k,pid) in choices.lookup.items() if "2.5-fold" in idx.by_id[pid].text)
    passage=choices.resolve(ref).text
    metric={"id":"section.04.1.0","group":"section.04.1","text":"활성 조림 면적은 2.5배 확대됐다.","source_keys":[why],"context":""}
    old={metric["id"]:{"kind":"fact","anchors":[]}}
    schema=quality_schema(choices,[metric])
    assert schema["properties"]["units"]["properties"][metric["id"]]["anyOf"][0]["properties"]["checks"]["properties"]["metric_and_value"]["enum"]==["match"]
    assert {"report_metric","original_metric"}<=required_bindings(metric)
    rejected={"units":{metric["id"]:{"decision":"revise","reason":"metric_meaning_mismatch","detail":"하천변 구역과 조림 면적은 다른 대상"}}}
    good,bad,invalid=decode_quality(rejected,choices,[metric],selected,old)
    assert not good and not invalid and bad[metric["id"]]["code"]=="metric_meaning_mismatch"
    # Fabricated source-side phrase must never be accepted as a binding.
    bindings={k:None for k in BINDINGS};bindings.update(report_metric="활성 조림 면적",original_metric="invented afforestation metric")
    for k in required_bindings(metric):
        if bindings[k] is None:bindings[k]=metric["text"] if k.startswith("report_") else passage
    wrong={"decision":"pass","checks":{k:"match" if k in required_checks(metric) else "not_applicable" for k in CHECKS},
           "bindings":bindings,**dict(zip(REFS,[ref,None,None,None]))}
    good,bad,invalid=decode_quality({"units":{metric["id"]:wrong}},choices,[metric],selected,old)
    assert not good and invalid[metric["id"]]=="quality_binding_not_literal"
    print("FINAL QUALITY ORIGINAL REPLAY: "+json.dumps({"qualified":len(docs),"selected":len(selected),
        "grounded_names":sum(bool(c.get("named_subject_original")) for c in cards.values()),
        "key_project_names":3,"mixed_name_route":True,"wrong_original_blocked":True,
        "numeric_object_mismatch_rejected_mock":True,"fabricated_binding_blocked":True,
        "paid_api_requests":0,"scope":"exact originals, mocked semantic verdict"}))
    return True
if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("revalidated_originals_json");run_replay(json.loads(Path(p.parse_args().revalidated_originals_json).read_text(encoding="utf-8")))
