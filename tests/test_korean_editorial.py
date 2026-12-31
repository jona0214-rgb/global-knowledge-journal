"""No live model involved. Actual-source replay is separate from these fixtures."""
import copy, tempfile, unittest
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
from report_pipeline.reading_table import canonicalize_reading_table,verify_reading_table,bound_reading_number
from report_pipeline.korean_terms import bind_writer_glossary,normalize_korean_terms
from report_pipeline.editorial_quality import editorial_issues,slot_text_issues,prepare_reader_editorial,unpaired_foreign_script
from report_pipeline.source_evidence import EvidenceError
from report_pipeline.claim_evidence import collect_units
from report_pipeline.local_repair import repair_wire_property,decode_repair_row
from report_pipeline.passage_index import PassageIndex,PassageChoices,ReviewResponseError
from report_pipeline.final_quality import required_checks,required_bindings,decode_quality
from report_pipeline.quantity_match import quantities,missing_quantities
import generate_report as gen


def fixture():
    docs=[]
    for i,(title,text) in enumerate([
        ('Whychus Creek study','Whychus Creek Stage 0 restoration reconnects a floodplain. The active riparian area increased by 2.5-fold.'),
        ('Regional chronology','The regional chronology uses original sediment samples. Glacial Lake Rise is an observed case.'),
        ('Carbon processes','Carbon processes in a coastal wetland depend on specified conditions and field observations.'),
        ('Prime Hook National Wildlife Refuge','Prime Hook National Wildlife Refuge restoration has been completed. The study describes habitat.'),
        ('Kissimmee River','Kissimmee River backfilling and water flow restoration were completed in 2021.'),
        ('Wetland context','Wetland study context discusses anadromous salmonids and habitat. A water storage example is 1.5 cubic meters per square meter.'),
    ],1):
        docs.append({'title':title,'publisher':f'Institution {i}','url':f'https://example.org/{i}','document_text':text})
    report={'title':'예시 제목','abstract':'Whychus Creek에서 Stage 0 사례를 설명한다.','quotation':{'quote':'Whychus Creek', 'source_language':'en','korean_translation':'하천 복원을 설명한다.'},'sections':[
        {'id':'01','title':'설명','source_keys':['source_1','source_5'],'body':['Whychus Creek의 Stage 0 및 Kissimmee 강 복원에 대해 설명한다.','Kissimmee River의 백필링은 사례의 방법이다.']},
        {'id':'05','title':'현황','source_keys':['source_6'],'body':['이는 устойчив한 지역 규모의 설명이다.']},
    ],'sources':[{k:d[k] for k in ('title','publisher','url')} for d in docs],
        'tables':[{'id':'table_4','title':'더 읽을 거리','headers':['관심사','읽을 자료','확인할 질문'],'rows':[
            ['배경','AI made-up title [source_2]','지역의 변화는 무엇인가?'],['사례','source_5','사업 과정은 무엇인가?'],['생태','source_1','조사 범위는 무엇인가?'],['환경','source_4','어떤 조건에서 고려할까?'],['기초','source_6','어떤 지표를 살펴볼까?']],'caption':'설명','placement_hint':'08'}], 'further_reading':[]}
    return report,docs

class KoreanEditorialTests(unittest.TestCase):
    def test_reading_binding_replaces_all_five_with_actual_titles_and_scopes(self):
        r,d=fixture();self.assertEqual(5,sum(x['code']=='visible_internal_evidence_id' for x in editorial_issues(r)))
        self.assertTrue(canonicalize_reading_table(r,d));self.assertTrue(verify_reading_table(r))
        self.assertEqual([2,5,1,4,6],[bound_reading_number(row[1],r['sources']) for row in r['tables'][0]['rows']])
        self.assertEqual([['source_2'],['source_5'],['source_1'],['source_4'],['source_6']],
             [u['source_keys'] for u in collect_units(r) if u['group'].startswith('table.table_4.') and u['group'][-1].isdigit()])
        self.assertFalse(canonicalize_reading_table(r,d))
        r['tables'][0]['rows'][0][1]='Wrong title [2]'
        with self.assertRaises(EvidenceError):verify_reading_table(r)

    def test_invalid_or_duplicate_selector_discarded_no_guessed_bibliography(self):
        r,d=fixture();r['tables'][0]['rows']=[['관심','source_9','어떤 내용인가?'],['관심','source_2','어떤 내용인가?'],['관심','source_2','무엇인가?'],['관심','Fake author','어떤 내용인가?']]
        canonicalize_reading_table(r,d);self.assertTrue(verify_reading_table(r))
        self.assertEqual(3,len(r['tables'][0]['rows']))
        self.assertEqual([2,1,3],[bound_reading_number(row[1],r['sources']) for row in r['tables'][0]['rows']])
        r['sources'][0]['title']='Tampered source'
        with self.assertRaises(EvidenceError):canonicalize_reading_table(r,d)

    def test_first_mention_and_bilingual_model_candidate_source_bound(self):
        r,d=fixture();r['sections'][0]['body'].append('Glacial Lake Rise에 대한 Glacial Lake Rise 설명이다.')
        valid=bind_writer_glossary([{'original':'Glacial Lake Rise','ko':'빙하호 수위 상승','source_key':'source_2'},
             {'original':'Invented term','ko':'없는 용어','source_key':'source_3'},
             {'original':'Glacial Lake Rise','ko':'잘못된 연결','source_key':'source_5'}],d)
        self.assertEqual(1,len(valid));sources=copy.deepcopy(r['sources']);quote=r['quotation']['quote']
        r['_claim_audit']={'stale':True};normalize_korean_terms(r,d)
        self.assertEqual('와이추즈 크리크(Whychus Creek)에서 스테이지 0(Stage 0) 사례를 설명한다.',r['abstract'])
        self.assertIn('와이추즈 크리크의 스테이지 0 및 키시미 강(Kissimmee River)',r['sections'][0]['body'][0])
        self.assertIn('키시미 강의 되메우기(backfilling)',r['sections'][0]['body'][1])
        self.assertIn('빙하호 수위 상승(Glacial Lake Rise)에 대한 빙하호 수위 상승',r['sections'][0]['body'][2])
        self.assertEqual(sources,r['sources']);self.assertEqual(quote,r['quotation']['quote']);self.assertNotIn('_claim_audit',r)
        snapshot=copy.deepcopy(r);self.assertFalse(normalize_korean_terms(r,d));self.assertEqual(snapshot,r)

    def test_foreign_fragment_and_bilingual_exceptions(self):
        r,d=fixture();prepare_reader_editorial(r,d)
        self.assertEqual([('section.05.0','report_language_mismatch')],[(x['field'],x['code']) for x in editorial_issues(r)])
        for val in ('이는 устойчив한 변화다.','이 과정에는 テスト가 끼어 있다.','이는 示例文字와 섞였다.'):
            self.assertTrue(unpaired_foreign_script(val))
        for val in ('모스크바(Москва)는 지명이다.','도쿄(東京)는 도시다.','알파(α) 및 p53 단백질이다.','습지 생태계(Wetland ecosystem)의 특징'):
            self.assertFalse(unpaired_foreign_script(val))
        self.assertTrue(slot_text_issues('section.05.0','이는 지속 가능한 변화이며 내부 근거 source_1을 참조한다.'))

    def test_fixed_shape_and_contextual_metric_checks(self):
        r,d=fixture();idx=PassageIndex(d);packet,_=idx.packet(keys={'source_1'});choices=PassageChoices(idx,packet)
        slot={'value':['항목','자료','질문?'],'source_keys':['source_1'],'path':('tables',0,'rows',0),'context':''}
        prop=repair_wire_property(slot,choices)
        self.assertEqual(3,prop['properties']['text']['minItems']);self.assertEqual(3,prop['properties']['text']['maxItems'])
        with self.assertRaisesRegex(ReviewResponseError,'repair_text_shape'):
            decode_repair_row('table.table_4.0',slot,{'text':['항목','질문?'],'passage_ids':[]},prop,choices)
        unit={'id':'table.table_1.0.0','group':'table.table_1.0','text':'식생 다양성 | 2.5배 증가','context':'복원 전 상태 | 복원 후 변화','source_keys':['source_1']}
        self.assertIn('metric_and_value',required_checks(unit));self.assertIn('observed_or_expected',required_checks(unit))
        self.assertTrue({'report_metric','original_metric'}<=required_bindings(unit))
        verdict={'units':{unit['id']:{'decision':'revise','reason':'metric_meaning_mismatch','detail':'면적과 식생 다양성은 다른 지표'}}}
        good,bad,invalid=decode_quality(verdict,choices,[unit],d,{unit['id']:{'kind':'fact','anchors':[]}})
        self.assertFalse(good);self.assertFalse(invalid);self.assertIn(unit['id'],bad)
        self.assertEqual({('m2','1'),('m3','1.5')},quantities('1㎡당 1.5㎥'))
        self.assertTrue(missing_quantities('1㎡당 1.5㎥',['1.5 square meters per 1 square meter']))

    def test_html_bound_reading_source_once_and_legacy_unchanged(self):
        import run_daily_report as runner
        r,d=fixture();canonicalize_reading_table(r,d)
        full=runner.create_mock_report('2026-12-29',{})
        full.update(tables=r['tables'],sources=r['sources'],further_reading=r['further_reading'],claim_citations={'table.table_4.0':[2]})
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'preview.html';runner.render_html(full,path);html=path.read_text()
        self.assertEqual(1,html.count('href="#source-2"'))
        self.assertIn('href="#source-2" title="Regional chronology"',html)
        self.assertIn('원문 [2]',html)
        self.assertNotIn('AI made-up title',html)

    def test_schema_glossary_wire_only(self):
        canonical=gen.load_json(gen.REPORT_SCHEMA_PATH)['schema'];schema=gen.build_api_response_schema(canonical)
        self.assertNotIn('presentation_glossary',canonical['properties'])
        self.assertIn('presentation_glossary',schema['required'])
        self.assertEqual(list(gen.API_SOURCE_KEYS),schema['properties']['presentation_glossary']['items']['properties']['source_key']['enum'])

if __name__=='__main__':unittest.main()
