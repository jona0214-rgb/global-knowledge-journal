"""Read-only real original retrieval + explicit mock case-selection replay.

No OpenAI calls. A fixture source-kind is used AFTER actual publisher proof;
this tests case routing/contract/proof, NOT live AI general qualification.
No unverified source can be published by this script. Run on a network-enabled
runner separately from the production daily schedule.
"""
from __future__ import annotations
import json
import re
from collections import Counter
from report_pipeline.case_evidence import empty_case,case_profile
from report_pipeline.case_reassessment import CaseReviewPacket,rank_score,pick_documents,new_budget,proof_valid
from report_pipeline.case_specificity import actual_record_span
from report_pipeline.source_documents import retrieve_document
from report_pipeline.document_identity import publisher_proof,verify_publisher_proof,source_origins
from report_pipeline.source_qualification import norm

URL="https://www.seouledc.or.kr/ko/page/introduce"
NAME="서울에너지드림센터"

def main():
    # Known first-party URL from trial 52893095951; no cached verdict.
    d=retrieve_document({"url":URL,"title":"","case_hint":NAME})
    identity,reason=publisher_proof(d)
    print("ACTUAL RECORD REPLAY ORIGINAL: "+json.dumps({"title":d['title'],"body_chars":len(d['document_text']),"identity_method":identity.get('method') if identity else None,"identity_reason":reason,"document_sha256":d['document_sha256']},ensure_ascii=False))
    assert "드림센터 소개" in d["title"] and "개인정보 처리방침" not in d["title"],"incorrect original page title"
    assert identity and not reason
    d.update(publisher=identity['name'],publisher_identity=identity,kind='authoritative_reference',case_evidence=empty_case(),source_origins=source_origins(d))
    assert verify_publisher_proof(d,identity,d['publisher'])
    assert norm(NAME) in norm(d['document_text'])
    assert "개인정보의 처리 목적" not in d["document_text"],"hidden modal leaked into original body"
    ranked=rank_score(d); assert ranked>0 and pick_documents([d],new_budget())==[d]
    p=CaseReviewPacket([d],"지속가능한 건축")
    packet,_=p.model_view();entry=packet['source_1'];groups=entry['passage_groups'];passages=dict(entry['passages'])
    print("ACTUAL RECORD REPLAY ROUTING: "+json.dumps({"rank":ranked,"shown_passages":len(passages),"groups":{k:len(v) for k,v in groups.items()},"publisher_role":identity['role'],"firsthand_kind":entry['firsthand_kind']}))
    allowed=lambda key,predicate:[pid for pid in groups[key] if predicate(passages[pid])]
    names=[pid for pid,t in passages.items() if NAME in t]
    actors=allowed('record_identity_actor',lambda t:identity['name'] in t)
    origin_ids=list(dict.fromkeys(groups['origin']+groups['executed']))
    origins=[pid for pid in origin_ids if re.search(r'운영현황|위탁기관|설계기관|개관|운영|설계|적용기술',passages[pid])]
    periods=allowed('record_time_fact',lambda t:actual_record_span(t,'period') in {'2012년','2012'})
    # Prefer explicit installed/applied technology; fall back to genuine opening
    # (actual state), never a target or plan. No invented names/dates/claims.
    actions=allowed('record_action_fact',lambda t:bool(re.search('설치된|적용된',actual_record_span(t,'action'))))
    if not actions:actions=allowed('record_action_fact',lambda t:'개관' in actual_record_span(t,'action'))
    print("ACTUAL RECORD REPLAY AVAILABLE: "+json.dumps({"case":len(names),"actor":len(actors),"origin":len(origins),"period_2012":len(periods),"actual_action":len(actions)}))
    assert names and actors and origins and periods and actions,"original record anchors unavailable under bounded source extraction"
    issuer=next(x['id'] for x in entry['identity_candidates'] if x['name']==identity['name'])
    # Selection of the nearest same-case identity supports record attribution.
    # Deterministic known-case mock, not generated or evaluated by a model.
    e={"name":NAME,"target":NAME,"time_basis":"period","action_status":"completed",
       "case_id":names[0],"target_id":names[0],"origin_id":origins[0],"actor_id":actors[0],
       "period_id":periods[0],"action_id":actions[0],"identity_id":issuer}
    verdict={"sources":{"source_1":{"decision":"firsthand_record","evidence":e}}}
    out,why=p.evaluate_model(verdict)
    print("ACTUAL RECORD REPLAY VERDICT: "+json.dumps({"accepted":len(out),"reasons":why,"profile":case_profile(out[0]) if out else None,"paid_calls":0,"mock_semantic_selection":True}))
    assert len(out)==1,why
    proof=out[0]['case_review_proof']
    assert proof_valid(proof,out[0]['kind'],out[0]['case_evidence'],d['document_text'],require_specific=True,publisher_identity=identity,metadata=d['document_metadata'])
    assert 'detail' not in proof['anchors'] and 'outcome' not in proof['specificity']['literals']
    # Impossible fabricated result cannot be smuggled into _record contract.
    invalid={"sources":{"source_1":{"decision":"firsthand_record","evidence":{**e,"detail_id":e['action_id']}}}}
    assert not p.evaluate_model(invalid)[0]
    print("ACTUAL RECORD REPLAY: exact original proof passed; fabricated outcome field rejected; no live AI or publication")

if __name__=='__main__':main()
