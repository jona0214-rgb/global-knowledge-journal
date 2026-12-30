"""Exact already-qualified originals + synthetic editorial/negative examples.
No paid model, publication, original-text upload, or private draft contents.
"""
import argparse,json
from pathlib import Path
from urllib.parse import urlsplit
from report_pipeline.source_documents import finalize_verified_documents
from report_pipeline.passage_index import PassageIndex,PassageChoices,UnsupportedEvidenceError
from report_pipeline.source_fact_cards import revalidate_cards,bind_subject_identities
from report_pipeline.reading_table import verify_reading_table,bound_reading_number
from report_pipeline.editorial_quality import prepare_reader_editorial,editorial_issues
from report_pipeline.claim_evidence import validate_claim_batch
from report_pipeline.final_quality import required_checks,decode_quality
from report_pipeline.quantity_match import quantities,missing_quantities


def run(docs):
    selected=finalize_verified_documents(docs);index=PassageIndex(selected)
    def key(host):return next(k for k,d in index.documents.items() if urlsplit(d['url']).hostname==host)
    why,prime,kiss=key('www.mdpi.com'),key('www.fws.gov'),key('www.sfwmd.gov')
    cards=revalidate_cards(index,{});bind_subject_identities(index,cards)
    sources=[{k:d[k] for k in ('title','publisher','url')} for d in selected]
    report={'sources':sources,'abstract':'Whychus Creek 및 Stage 0을 읽어 본다.','sections':[{'id':'05','title':'사례','source_keys':[why,kiss,prime],'body':['Whychus Creek과 Kissimmee 강 사례를 살펴본다.','Prime Hook 보호구역을 읽는다.','이는 пример한 혼입 검사이다.']}],
            'tables':[{'id':'table_4','title':'<표4> 더 읽을 거리','headers':['관심사','읽을 자료','확인할 질문'],'rows':[[f'관심 {i}',f'임의 제목 [{k}]',f'자료 {i}에서 어떤 내용을 확인할까?'] for i,k in enumerate(list(index.documents)[:5],1)],'caption':'참고 자료','placement_hint':'08'}],'further_reading':[]}
    before=editorial_issues(report);prepare_reader_editorial(report,selected);after=editorial_issues(report)
    assert sum(x['code']=='visible_internal_evidence_id' for x in before)==5
    assert not any(x['code']=='visible_internal_evidence_id' for x in after)
    assert sum(x['code']=='report_language_mismatch' for x in after)==1
    assert verify_reading_table(report);assert [bound_reading_number(r[1],sources) for r in report['tables'][0]['rows']]==list(range(1,6))
    assert '와이추즈 크리크(Whychus Creek)' in report['abstract'] and '키시미 강(Kissimmee River)' in report['sections'][0]['body'][0]
    assert '프라임 훅' in report['sections'][0]['body'][1]
    unit={'id':'section.05.0.0','group':'section.05.0','text':'키시미 강 복원 공사는 완료됐다.','source_keys':[prime,kiss],'context':''}
    original=index.by_source[prime][0].text
    try:validate_claim_batch([unit],selected,{'claims':[{'id':unit['id'],'kind':'fact','supported':True,'issue':'','anchors':[{'source_key':prime,'assertion':unit['text'],'passage':original}]}]})
    except UnsupportedEvidenceError as e:assert e.code=='claim_named_source_mismatch'
    else:raise AssertionError('Korean alias accepted wrong source')
    packet,_=index.packet(keys={why});choices=PassageChoices(index,packet)
    assert any('2.5-fold' in p.text for p in index.by_source[why])
    u={'id':'table.table_1.0.0','group':'table.table_1.0','text':'식생 다양성 | 2.5배 증가','source_keys':[why],'context':'기능 | 복원 전 상태 | 복원 후 변화'}
    assert {'metric_and_value','observed_or_expected'}<=required_checks(u)
    good,bad,invalid=decode_quality({'units':{u['id']:{'decision':'revise','reason':'metric_meaning_mismatch','detail':'면적과 다양성은 다른 지표'}}},choices,[u],selected,{u['id']:{'kind':'fact','anchors':[]}})
    assert not good and not invalid and bad[u['id']]['code']=='metric_meaning_mismatch'
    assert quantities('1㎡당 1.5㎥')=={('m2','1'),('m3','1.5')}
    assert missing_quantities('1㎡당 1.5㎥',['1.5 square meters per 1 square meter'])
    print('KOREAN EDITORIAL ORIGINAL REPLAY: '+json.dumps({'qualified':len(docs),'selected':len(selected),'reading_rows':5,'internal_ids_before':5,'internal_ids_after':0,'foreign_fragment_detected':1,'named_ko_original_first_mention':3,'wrong_korean_name_source_blocked':True,'metric_semantic_rejection_mock':True,'wrong_unit_blocked':True,'paid_calls':0,'scope':'actual revalidated originals; synthetic editorial rows and semantic negative verdict'}))

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('revalidated_originals_json');run(json.loads(Path(p.parse_args().revalidated_originals_json).read_text(encoding='utf-8')))
