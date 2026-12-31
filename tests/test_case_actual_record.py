"""Actual-record cases are not performance evidence; existing outcome gates remain intact."""
import copy
import hashlib
import json
from types import SimpleNamespace
from unittest.mock import Mock, patch

from test_case_reassessment import original, choose, row
from test_source_registry import candidates_response
import generate_report as gen
from report_pipeline.case_evidence import case_profile, has_case, empty_case
from report_pipeline.case_reassessment import (CaseReviewPacket, candidate_diagnostics, new_budget,
    pick_documents, proof_valid, rank_score, schema, _matches_model_schema)
from report_pipeline.case_specificity import actual_record_span
from report_pipeline.document_identity import make_record
from report_pipeline.passage_index import writer_packet
from report_pipeline.source_registry import make_entry, reuse_entry
from test_source_registry import NOW


def actual_doc(i=1, *, title="한빛 디자인관", publisher="한빛문화재단", action="한빛 디자인관에 설치된 자연채광 설비와 외부 차양은 실제 건축물의 설계 요소다.", kind="official_report"):
    d=original(i)
    text=(f"{title} 운영현황. {publisher}은 {title}의 운영기관이다. "
          f"{title} 설립연도 2018년 5월 10일. {action} "
          "시설 안내에는 방문객을 위한 개별 공간과 실제 설계 요소가 설명되어 있다. ")*5
    d.update(title=title,publisher=publisher,kind=kind,case_hint=title,document_text=text,
        document_sha256=hashlib.sha256(text.encode()).hexdigest(),
        document_metadata={"citation_title":[title],"citation_publisher":[publisher]},
        publisher_identity=make_record(publisher,"publisher","citation_publisher"),source_origins=[],
        qualification_anchor_start=0,qualification_anchor_end=100,anchor_sha256=hashlib.sha256(text[:100].encode()).hexdigest())
    return d


def model_record(packet, doc, *, secondary=False):
    """Known fixture fragments only: explicitly selects legal IDs, no API."""
    p=packet
    group=p['passage_groups']
    get=lambda ids,needle:next(k for k,t in p['passages'] if k in ids and needle in t)
    ids=[k for k,_ in p['passages']]
    case=get(ids,doc['title'])
    origin=get(group['origin'],doc['publisher'])
    action=get(group['record_action_fact'],'설치된 자연채광')
    period=get(group['record_time_fact'],'2018년')
    data={"name":doc['title'],"target":doc['title'],"case_id":case,"target_id":case,
          "origin_id":origin,"actor_id":origin,"period_id":period,"action_id":action,
          "time_basis":"period","action_status":"completed"}
    if secondary:data.update(actor=doc['publisher'],origin=doc['publisher'])
    else:data['identity_id']=next(x['id'] for x in p['identity_candidates'] if x['name']==doc['publisher'])
    return {"decision":"secondary_record" if secondary else "firsthand_record","evidence":data}


def test_actual_korean_record_without_outcome_and_cache():
    d=actual_doc();budget=new_budget()
    assert rank_score(d)>0 and pick_documents([d],budget)==[d]
    p=CaseReviewPacket([d],"지속가능 건축")
    packet,_=p.model_view();response={"sources":{"source_1":model_record(packet['source_1'],d)}}
    contract=schema(packet)
    assert _matches_model_schema(response,contract,contract['$defs'])
    docs,why=p.evaluate_model(response)
    assert len(docs)==1,why
    assert has_case(docs) and case_profile(docs[0])=='actual_record'
    proof=docs[0]['case_review_proof']
    assert proof['version']==3 and proof['profile']=='actual_record'
    assert 'detail' not in proof['anchors'] and 'outcome' not in proof['specificity']['literals']
    assert proof_valid(proof,docs[0]['kind'],docs[0]['case_evidence'],d['document_text'],require_specific=True,publisher_identity=d['publisher_identity'])
    assert writer_packet(docs)['source_1']['case_profile']=='actual_record'
    entry=make_entry(docs[0],NOW,1,1)
    assert entry and reuse_entry(entry,d)
    tampered=copy.deepcopy(proof);tampered['specificity']['literals']['action']['sha256']='0'*64
    assert not proof_valid(tampered,docs[0]['kind'],docs[0]['case_evidence'],d['document_text'],require_specific=True)
    tampered=copy.deepcopy(proof);tampered['profile']='observed_record'
    assert not proof_valid(tampered,docs[0]['kind'],docs[0]['case_evidence'],d['document_text'],require_specific=True)


def test_descriptive_reference_can_be_direct_only_with_verified_own_record():
    d=actual_doc(kind='authoritative_reference');p=CaseReviewPacket([d],"design")
    packet,_=p.model_view();response={"sources":{"source_1":model_record(packet['source_1'],d)}}
    out,why=p.evaluate_model(response)
    assert len(out)==1,why
    assert out[0]['kind']=='primary_document'
    # Reposted record never acquires firsthand status merely from the host.
    d['source_origins']=[make_record('다른 문화재단','article_origin','body_attribution')]
    p=CaseReviewPacket([d],"design");packet,_=p.model_view()
    response={"sources":{"source_1":model_record(packet['source_1'],d)}}
    assert not p.evaluate_model(response)[0]


def test_negative_actual_records_and_no_unverified_outcome():
    examples=["The Atlas building was not built.","Atlas Center will be opened in 2028.",
              "한빛 디자인관은 아직 건립되지 않았다.","한빛 디자인관 개관 예정 2028년.",
              "한빛 디자인관에 태양광 설비 설치 계획.","실제로 적용되지 않은 설계안.",
              "시설규모 3,000㎡. 적용기술 목록.","Architecture concept only; planned construction in 2028."]
    assert all(not actual_record_span(t,'action') for t in examples)
    d=actual_doc();p=CaseReviewPacket([d],"design");packet,_=p.model_view()
    r=model_record(packet['source_1'],d)
    r['evidence']['detail_id']=r['evidence']['action_id']
    # Strict schema cannot silently add an outcome receipt to a descriptive case.
    assert not p.evaluate_model({'sources':{'source_1':r}})[0]
    r=model_record(packet['source_1'],d);r['evidence']['name']='실재하지 않는 건물';r['evidence']['target']='실재하지 않는 건물'
    assert not p.evaluate_model({'sources':{'source_1':r}})[0]
    r=model_record(packet['source_1'],d);r['evidence']['action_id']='p9999'
    assert not p.evaluate_model({'sources':{'source_1':r}})[0]


def test_three_profiles_keep_legacy_outcome_and_research_proofs():
    a,b=original(1),original(2,research=True)
    review=CaseReviewPacket([a,b],'restoration')
    out,why=review.evaluate({'sources':{'source_1':row(review.packet['source_1']),'source_2':row(review.packet['source_2'],True)}})
    assert len(out)==2,why
    assert [case_profile(d) for d in out]==['observed_record','research_record']
    # Missing method/result or outcome still cannot be passed as research.
    r=row(review.packet['source_2'],True);r['detail_id']=r['outcome']=''
    assert not review.evaluate({'sources':{'source_1':{'bad':'bad'},'source_2':r}})[0]


def test_case_routing_diagnostics_cover_all_candidates():
    actual=actual_doc();generic=original(2,generic=True);invalid={**original(3),'publisher_identity':{}}
    budget=new_budget();chosen=pick_documents([actual,generic,invalid],budget)
    rows=candidate_diagnostics([actual,generic,invalid],budget,chosen)
    assert [r['decision'] for r in rows]==['selected','no_candidate_signals','core_not_ready']
    assert all(len(r['url_id'])==16 and 'url' not in r for r in rows)


def test_first_case_review_before_six_sources_and_reserved_final_review():
    # Early candidate is intentionally rejected; later candidate can still be
    # assessed, independent of context-source count.
    docs=[actual_doc(1),*[original(i,generic=True) for i in range(2,8)],actual_doc(8,title='두번째 디자인관',publisher='두번째 재단',action='두번째 디자인관에 설치된 자연채광 설비와 차양은 실제 건축 설계에 쓰였다.')]
    for i,d in enumerate(docs[1:7],2):
        d['document_text']=' '.join(f'General educational domain {i} element {j} concept {i*j} describes abstract principles.' for j in range(80))
        d['document_sha256']=hashlib.sha256(d['document_text'].encode()).hexdigest()
    # Search discovery mocks return only one early source; then enough context and a late case.
    client=Mock();responses=[candidates_response([1]),candidates_response(range(2,9))]
    searches=[];stages=[]
    def replies(*args,**kwargs):
        assert kwargs.get('tools');searches.append(1);return responses.pop(0)
    client.responses.create.side_effect=replies
    def reassess(client,topic,qualified,budget,*,early=False):
        chosen=pick_documents(qualified,budget)
        if not chosen:return []
        stages.append((early,len(qualified),budget['remaining_requests']))
        budget['remaining_requests']-=1;budget['seen'].update((d['document_sha256'],d.get('document_url') or d['url']) for d in chosen)
        if early:return []
        late=next(d for d in chosen if d['title']=='두번째 디자인관')
        p=CaseReviewPacket([late],topic);packet,_=p.model_view();out,why=p.evaluate_model({'sources':{'source_1':model_record(packet['source_1'],late)}})
        assert out,why
        return out
    with patch.object(gen,'retrieve_candidates',side_effect=lambda cs,**kw:[d for c in cs for d in docs if d['url']==c['url']]),patch.object(gen,'assess_source_documents',side_effect=lambda c,t,d,**kw:d),patch.object(gen,'discover_external_candidates',return_value=[]),patch.object(gen,'official_candidates',return_value=[]),patch.object(gen,'reassess_qualified_cases',side_effect=reassess):
        chosen=gen.research_report_sources(client,'2026-12-31','architecture')
    assert len(chosen)==6 and has_case(chosen)
    assert stages==[(True,1,2),(False,8,1)] and len(searches)==2


def test_cross_domain_actual_record_exhibition_and_policy():
    cases=[('North Hall exhibition','North City Museum','North Hall exhibition opened in 2019. North City Museum operated the North Hall exhibition.'),
           ('River Permit Act','River County Authority','River Permit Act was enacted in 2020. River County Authority implemented the River Permit Act.')]
    for title,publisher,action in cases:
        d=actual_doc(title=title,publisher=publisher,action=action)
        text=(f'{title} official record. {publisher} operated and documented {title}. {action} ' 
              'The original record identifies the named entity and provides contextual background without measured performance.')*5
        d['document_text']=text;d['document_sha256']=hashlib.sha256(text.encode()).hexdigest()
        p=CaseReviewPacket([d],title);data,_=p.model_view();q=data['source_1'];groups=q['passage_groups'];by_id=dict(q['passages'])
        case=next(k for k,t in q['passages'] if title in t)
        actor=next(k for k in groups['record_identity_actor'] if publisher in by_id[k])
        origin=next(k for k in groups['origin'] if publisher in by_id[k])
        period=next(k for k in groups['record_time_fact'] if actual_record_span(by_id[k],'period') in {'2019','2020'})
        action=next(k for k in groups['record_action_fact'] if title in actual_record_span(by_id[k],'action'))
        r={'decision':'firsthand_record','evidence':{'name':title,'target':title,'case_id':case,'target_id':case,'actor_id':actor,'origin_id':origin,'period_id':period,'action_id':action,'identity_id':q['identity_candidates'][0]['id'],'time_basis':'period','action_status':'completed'}}
        out,why=p.evaluate_model({'sources':{'source_1':r}})
        assert len(out)==1,why
        assert case_profile(out[0])=='actual_record'


def test_record_period_is_event_specific_not_publication_or_doi():
    assert not actual_record_span('Published online 2026. Architecture principles.','period')
    assert not actual_record_span('doi: 10.1234/abcdef','period','record_identifier')
    assert actual_record_span('North Hall exhibition opened in 2019.','period')=='2019'
    assert actual_record_span('소장번호: A12345','period','record_identifier')


def load_tests(loader, tests, pattern):
    # Production CI uses unittest discovery; keep these function-based
    # regression cases visible to that entry point as well as pytest.
    import unittest
    for name,func in sorted(globals().items()):
        if name.startswith('test_') and callable(func):tests.addTest(unittest.FunctionTestCase(func))
    return tests
