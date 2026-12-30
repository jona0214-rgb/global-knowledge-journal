"""Deterministic ID and recovery regression; mock semantic decisions only."""
import copy,json,sys,unittest
from pathlib import Path
from unittest.mock import Mock,patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
import generate_report as gen
from report_pipeline.final_quality import (CHECKS,BINDINGS,REFS,required_checks,required_bindings,quality_schema,decode_quality,report_spans,risk_units,risk_priority,quantity_cards)
from report_pipeline.passage_index import PassageIndex,PassageChoices,ReviewResponseError
from report_pipeline.reading_table import apply_reading_plan,verify_reading_table,bound_reading_number
from report_pipeline.korean_terms import normalize_korean_terms,bind_writer_glossary
from test_korean_editorial import fixture
from test_final_quality import scope_fixture,model_response,fake_quality_row,approve_fixture_measurements

class SpanQualityTests(unittest.TestCase):
    def test_nonquantitative_cultural_claim_must_use_null_bindings(self):
        report,docs=fixture();docs[5]['document_text']='다수의 습지 지역은 역사적, 문화적, 종교적 의미를 지닌다. 해당 습지의 특징을 지역적 맥락에서 설명한다.'
        idx=PassageIndex(docs);packet,_=idx.packet(keys={'source_6'});choices=PassageChoices(idx,packet)
        u={'id':'section.03-3.2.4','group':'section.03-3.2','text':'일부 습지는 종교적·문화적 의미를 지닌다.','context':'사회 문화','source_keys':['source_6']}
        self.assertEqual(set(),required_bindings(u));schema=quality_schema(choices,[u]);binding=schema['properties']['units']['properties'][u['id']]['anyOf'][0]['properties']['bindings']['properties'];self.assertTrue(all(v=={'type':'null'} for v in binding.values()))
        alias=next(iter(choices.lookup));row=fake_quality_row(u,alias)
        good,bad,invalid=decode_quality({'units':{u['id']:row}},choices,[u],docs,{u['id']:{'kind':'fact'}});self.assertEqual(1,len(good));self.assertFalse(bad);self.assertFalse(invalid)
        row['bindings']['original_metric']='copied phrase'
        _,_,invalid=decode_quality({'units':{u['id']:row}},choices,[u],docs,{u['id']:{'kind':'fact'}});self.assertEqual('quality_unneeded_binding_not_null',invalid[u['id']])

    def test_quantities_and_selected_span_ids(self):
        r,docs=fixture();idx=PassageIndex(docs);packet,_=idx.packet(keys={'source_1'});choices=PassageChoices(idx,packet);alias=next(a for a in choices.lookup if '2.5-fold' in choices.resolve(a).text)
        u={'id':'table.table_1.0.0','group':'table.table_1.0','text':'활성 하천변 구역 면적 | 2.5배 증가','context':'전후 비교','source_keys':['source_1']}
        self.assertEqual(0,risk_priority(u));self.assertEqual('r0',next(iter(report_spans(u))))
        self.assertTrue(any(c['passage_alias']==alias and c['quantity_type']=='fold' and c['value']=='2.5' for c in quantity_cards(choices,[u])))
        rows=approve_fixture_measurements(choices,"active riparian area","활성 하천변 구역 면적")
        row=fake_quality_row(u,alias,measurement_rows=rows);prior={u['id']:{'kind':'fact'}}
        good,bad,invalid=decode_quality({'units':{u['id']:row}},choices,[u],docs,prior);self.assertFalse(bad);self.assertFalse(invalid);self.assertEqual('2.5',good[u['id']]['quantity_proofs'][0]['value'])
        self.assertEqual(choices.resolve(alias).id,good[u['id']]['binding_proofs']['original_metric']['passage_id'])
        row['bindings']['original_metric']='p9999';_,_,invalid=decode_quality({'units':{u['id']:row}},choices,[u],docs,prior);self.assertEqual('quality_binding_not_selected',invalid[u['id']])
        row=fake_quality_row(u,alias,measurement_rows=rows);row['bindings']['report_metric']='r999';_,_,invalid=decode_quality({'units':{u['id']:row}},choices,[u],docs,prior);self.assertEqual('quality_unknown_report_span',invalid[u['id']])
        wrong={**u,'text':'홍수 조절 능력 | 2.5배 증가'}
        good,bad,invalid=decode_quality({'units':{wrong['id']:{'decision':'revise','reason':'metric_meaning_mismatch','detail':'면적과 조절 능력은 다른 지표'}}},choices,[wrong],docs,prior);self.assertFalse(good);self.assertFalse(invalid);self.assertIn(wrong['id'],bad)

    def test_final_review_finishes_remaining_batches_and_reuses_good_cache(self):
        report,docs=scope_fixture();units=risk_units(report,report['_claim_audit']);target=next(u['id'] for u in units if required_bindings(u));seen=[];cache={};client=Mock()
        def reply(fail=True):
            def inner(**kw):
                data=json.loads(kw['input'][1]['content']);rows={}
                for u in data['units']:
                    seen.append(u['id']);refs=[v for v in u['prior_reference_ids'] if v];rows[u['id']]=fake_quality_row(u,refs[0],measurement_rows=data.get('source_measurements',[]))
                    if fail and u['id']==target:rows[u['id']]['bindings'][next(iter(required_bindings(u)))]='not_an_id'
                return model_response({'units':rows})
            return inner
        client.responses.create.side_effect=reply()
        with patch.object(gen,'get_openai_client',return_value=client):
            with self.assertRaisesRegex(ReviewResponseError,'final_quality_retry_exhausted'):gen.review_final_quality(report,docs,quality_cache=cache)
        self.assertEqual(set(u['id'] for u in units),set(seen));self.assertEqual(len(units)-1,len(cache));self.assertNotIn('_quality_audit',report)
        seen.clear();client.responses.create.side_effect=reply(False)
        with patch.object(gen,'get_openai_client',return_value=client):gen.review_final_quality(report,docs,quality_cache=cache)
        self.assertEqual([target],seen);self.assertEqual(4,report['_quality_audit']['version'])

    def test_nested_name_and_aliases_normalize_once(self):
        report,docs=fixture();report['abstract']='와이커스 크릭(와이추즈 크리크(Whychus Creek))을 연구한다.'
        report['sections'][0]['body']=['왜커스 크릭과 와이커스 크릭의 사례다.','와이커스 크릭(Whychus Creek)을 다시 언급한다.']
        bind_writer_glossary([{'original':'Whychus Creek','ko':'와이커스 크릭','source_key':'source_1'}],docs)
        normalize_korean_terms(report,docs);self.assertEqual('와이추즈 크리크(Whychus Creek)를 연구한다.',report['abstract'])
        self.assertEqual(['와이추즈 크리크와 와이추즈 크리크의 사례다.','와이추즈 크리크를 다시 언급한다.'],report['sections'][0]['body'])
        copied=copy.deepcopy(report);normalize_korean_terms(report,docs);self.assertEqual(copied,report)

    def test_structured_reading_plan_retains_valid_rows_and_distinct_fallback(self):
        r,d=fixture();plan=[{'interest':'방법','source_key':'source_1','question':'어떤 방법을 사용했는가?'},{'interest':'방법','source_key':'source_2','question':'어떤 방법을 사용했는가?'},{'interest':'기간','source_key':'source_5','question':'어떤 기간을 다루는가?'},{'interest':'없는 출처','source_key':'source_99','question':'무엇을 설명할까?'}]
        apply_reading_plan(r,plan,d);self.assertTrue(verify_reading_table(r));rows=r['tables'][-1]['rows'];self.assertEqual(3,len(rows));self.assertEqual('어떤 방법을 사용했는가?',rows[0][2]);self.assertEqual([1,5],[bound_reading_number(x[1],r['sources']) for x in rows[:2]]);self.assertEqual(3,len({x[2] for x in rows}))
        schema=gen.build_api_response_schema(gen.load_json(gen.REPORT_SCHEMA_PATH)['schema']);self.assertEqual(3,schema['properties']['tables']['maxItems']);self.assertNotIn('further_reading',schema['properties']);self.assertEqual(list(gen.API_SOURCE_KEYS),schema['properties']['reading_plan']['items']['properties']['source_key']['enum'])

if __name__=='__main__':unittest.main()
