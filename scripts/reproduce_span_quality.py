"""No-model actual original checkpoint replay. Synthetic semantic verdicts
are demonstration of the contract, never proof that a live model judged it.
Changed originals are omitted, not requalified or used for publication.
"""
import argparse,json
from pathlib import Path
from urllib.parse import urlsplit
from report_pipeline.passage_index import PassageIndex,PassageChoices
from report_pipeline.final_quality import quality_schema,decode_quality,required_bindings,required_checks,risk_priority,quantity_cards,CHECKS,BINDINGS,REFS
from report_pipeline.measurement_cards import candidates,decode_measurements,bind_inventory,approved_rows
from report_pipeline.reading_table import apply_reading_plan,verify_reading_table
from report_pipeline.korean_terms import normalize_korean_terms


def run(docs):
    by_host={urlsplit(d['url']).hostname:d for d in docs}
    nie=by_host['www.nie.re.kr'];idx=PassageIndex([nie]);packet,_=idx.packet();choices=PassageChoices(idx,packet)
    alias=next(a for a in choices.lookup if '종교적' in choices.resolve(a).text and '문화적' in choices.resolve(a).text)
    u={'id':'section.03-3.2.4','group':'section.03-3.2','text':'일부 습지는 문화적·역사적·종교적 의미를 지닌다.','source_keys':['source_1'],'context':'사회 문화'}
    assert required_bindings(u)==set()
    schema=quality_schema(choices,[u])
    assert all(v=={'type':'null'} for v in schema['properties']['units']['properties'][u['id']]['anyOf'][0]['properties']['bindings']['properties'].values())
    prior={u['id']:{'kind':'fact'}};row={'decision':'pass','checks':{k:'match' if k in required_checks(u) else 'not_applicable' for k in CHECKS},'bindings':{k:None for k in BINDINGS},**dict(zip(REFS,[alias,None,None,None]))}
    good,bad,invalid=decode_quality({'units':{u['id']:row}},choices,[u],[nie],prior)
    assert len(good)==1 and not bad and not invalid
    metric_test=False
    if 'www.mdpi.com' in by_host:
        d=by_host['www.mdpi.com'];idx=PassageIndex([d]);packet,_=idx.packet();choices=PassageChoices(idx,packet)
        ref=next(a for a in choices.lookup if '2.5-fold' in choices.resolve(a).text and 'riparian area' in choices.resolve(a).text)
        m={'id':'table.table_1.0.0','group':'table.table_1.0','text':'홍수 조절 능력 | 2.5배 증가','context':'복원 전후','source_keys':['source_1']}
        assert risk_priority(m)<risk_priority(u)
        cards=quantity_cards(choices,[m],limit_per_source=100)
        candidate=next(x for x in cards if x['quantity_type']=='fold' and x['value']=='2.5' and 'active riparian area' in x['clause'])
        ref=candidate['passage_alias']
        raw={'occurrence_id':candidate['occurrence_id'],'metric_clause_id':candidate['numeric_clause_id'],'metric_ko':'활성 하천변 구역 면적','context_clause_id':None,'time_clause_id':None,'comparator_clause_id':None,'result_status':'observed'}
        accepted,invalid=decode_measurements([raw],choices,candidates(choices,[m],limit_per_source=100))
        assert accepted and not invalid
        bind_inventory(idx,accepted)
        prior={m['id']:{'kind':'fact'}}
        good,bad,invalid=decode_quality({'units':{m['id']:{'decision':'revise','reason':'metric_meaning_mismatch','detail':'활성 하천변 면적과 홍수 조절 능력은 다른 지표'}}},choices,[m],[d],prior)
        assert not good and len(bad)==1 and not invalid
        correct={**m,'text':'활성 하천변 구역 면적 | 2.5배 증가'}
        binding={k:('r0' if k.startswith('report_') else ref) if k in required_bindings(correct) else None for k in BINDINGS}
        row={'decision':'pass','checks':{k:'match' if k in required_checks(correct) else 'not_applicable' for k in CHECKS},'bindings':binding,**dict(zip(REFS,[ref,None,None,None]))}
        row['quantity_bindings']={'q1':candidate['occurrence_id']}
        good,bad,invalid=decode_quality({'units':{m['id']:row}},choices,[correct],[d],prior)
        assert len(good)==1 and not bad and not invalid
        assert good[m['id']]['quantity_proofs'][0]['value']=='2.5'
        row['bindings']['original_metric']='p99999';good,bad,invalid=decode_quality({'units':{m['id']:row}},choices,[correct],[d],prior)
        assert not good and invalid[m['id']]=='quality_binding_not_selected'
        metric_test=True
    sample=docs[:6];sources=[{k:d[k] for k in ('url','title','publisher')} for d in sample]
    report={'sources':sources,'tables':[], 'further_reading':[]}
    apply_reading_plan(report,[{'interest':f'탐구 {i}','source_key':f'source_{i}','question':f'자료 {i}의 설명 범위는 무엇인가?'} for i in range(1,6)],sample)
    assert verify_reading_table(report) and len(report['tables'][-1]['rows'])==5
    print('SPAN QUALITY ORIGINAL REPLAY: '+json.dumps({'exact_docs':len(docs),'nonquantitative_null_binding_pass_mock':True,'reading_rows':5,'quantity_metric_reject_and_valid_id_mock':metric_test,'paid_requests':0,'scope':'actual cached originals, synthetic semantic verdicts; no report/publication'}))

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('path');run(json.loads(Path(p.parse_args().path).read_text(encoding='utf-8')))
