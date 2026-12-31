"""Work-level identity, alternate routes, and official language discovery regression."""
import copy,json,tempfile,unittest
from pathlib import Path
from unittest.mock import Mock,patch
from test_source_registry import doc,NOW,TOPIC,POLICY,REPORT_DATE
from test_source_discovery_recovery import candidate_response,document
import generate_report as gen
from report_pipeline.work_identity import kci_key,work_keys,candidate_keys,same_work
from report_pipeline.source_documents import unique_documents,retrieve_candidates,public_evidence,finalize_verified_documents
from report_pipeline.source_registry import SourceRecovery,make_entry,reuse_entry,validate_entry
from report_pipeline.publication_gate import verify_source_work_identity
from report_pipeline.source_evidence import EvidenceError
from report_pipeline import external_discovery as external
from report_pipeline.official_sources import CATEGORY_GUIDES,official_candidates,official_guidance
from report_pipeline.source_search_policy import CATEGORY_CASES

A="https://www.kci.go.kr/kciportal/landing/article.kci?arti_id=ART001676835"
B="https://www.kci.go.kr/kciportal/ci/sereArticleSearch/ciSereArtiView.kci?sereArticleSearchBean.artiId=ART001676835"

def kci_doc(i,url):
    d=doc(i);d.update(url=url,document_url=url,title="Archival Memory on the Web: Web 2.0 Technologies for Collective Memory")
    d['document_metadata']['citation_title']=[d['title']]
    return d


class WorkIdentityRoutingTests(unittest.TestCase):
    def test_exact_kci_aliases_are_one_work_and_cache_one(self):
        a,b=kci_doc(1,A),kci_doc(2,B)
        self.assertNotEqual(a['document_sha256'],b['document_sha256'])
        self.assertEqual(('kci:ART001676835',),work_keys(a))
        self.assertEqual(work_keys(a),work_keys(b))
        out=unique_documents([a,b]);self.assertEqual(1,len(out));self.assertEqual([B],out[0]['alternate_urls'])
        self.assertEqual(a['document_text'],out[0]['document_text'])
        self.assertEqual('',kci_key('https://example.org/?arti_id=ART001676835'))
        self.assertEqual('',kci_key(A+'&token=sensitive'))
        self.assertNotEqual(kci_key(A),kci_key(A.replace('1676835','1676836')))
        with tempfile.TemporaryDirectory() as folder:
            cache=SourceRecovery(Path(folder),REPORT_DATE,TOPIC,POLICY,100,1,now=lambda:NOW)
            cache.record_qualified([a,b]);self.assertEqual(1,len(cache.entries));self.assertEqual(1,cache.metrics()['qualified_current'])
            entry=next(iter(cache.entries.values()));self.assertEqual([B],entry['alternate_urls'])
            self.assertEqual(['kci:ART001676835'],entry['work_identity_keys']);self.assertIsNotNone(reuse_entry(entry,a))
            self.assertIsNone(reuse_entry(entry,b))  # alternative is NOT cached proof
            bad={**entry,'work_identity_keys':[{}]};self.assertFalse(validate_entry(bad,NOW))

    def test_distinct_title_and_bibliographic_metadata(self):
        a,b=doc(1),doc(2);a['title']=b['title']='Same title but separate works'
        self.assertEqual(2,len(unique_documents([a,b])))
        for d in [a,b]:d['document_metadata'].update(citation_title=['An exact scholarly source title'],citation_author=['A. Example','B. Example'],citation_date=['2024/06/10'],citation_journal_title=['Test Journal'])
        self.assertTrue(same_work(a,b));self.assertEqual(1,len(unique_documents([a,b])))
        b['document_metadata']['citation_author']=['Different Author'];self.assertFalse(same_work(a,b))
        self.assertEqual(2,len(unique_documents([a,b])))
        b['document_metadata']['citation_author']=['A. Example','B. Example']
        for i,d in enumerate([a,b],1):d['doi_check']={'status':'crossref_no_linked_adverse_update','doi':f'10.1234/work{i}'}
        self.assertFalse(same_work(a,b));self.assertEqual(2,len(unique_documents([a,b])))
        b['doi_check']=a['doi_check'];self.assertEqual(1,len(unique_documents([a,b])))

    def test_manifest_recomputes_ids_and_rejects_duplicate(self):
        a,b=kci_doc(1,A),kci_doc(2,B)
        one=public_evidence([a]);verify_source_work_identity(one,1)
        with self.assertRaisesRegex(EvidenceError,'duplicate original work'):verify_source_work_identity(public_evidence([a,b]),1)
        one[0]['work_identity_keys']=['kci:ART000000000']
        with self.assertRaisesRegex(EvidenceError,'unverified source work identity'):verify_source_work_identity(one,1)
        with self.assertRaises(EvidenceError):verify_source_work_identity([{'url':A}],1)

    def test_alias_read_only_once_but_falls_back_if_unavailable(self):
        a,b=kci_doc(1,A),kci_doc(2,B);outcomes=[]
        with patch('report_pipeline.source_documents.retrieve_document',side_effect=[a,b]) as get:
            rows=retrieve_candidates([{'url':A},{'url':B}],require_minimum=False,outcomes=outcomes)
        self.assertEqual(1,get.call_count);self.assertEqual(1,len(rows));self.assertEqual([B],rows[0]['alternate_urls'])
        self.assertEqual(['read','duplicate_alias'],[o['status'] for o in outcomes]);outcomes=[]
        with patch('report_pipeline.source_documents.retrieve_document',side_effect=[EvidenceError('source HTTP 403'),b]) as get:
            rows=retrieve_candidates([{'url':A},{'url':B}],require_minimum=False,outcomes=outcomes)
        self.assertEqual(2,get.call_count);self.assertEqual(B,rows[0]['url']);self.assertEqual(['unavailable','read'],[o['status'] for o in outcomes])

    def test_alias_is_freshly_assessed_when_landing_page_ineligible(self):
        a,b=kci_doc(1,A),kci_doc(2,B)
        context=[document({'url':f'https://example.org/{i}'},'primary_document' if i==7 else 'editorial_report') for i in range(3,8)]
        raw=[A,B,*[d['url'] for d in context]]
        response={'id':'one','status':'completed','output':[{'type':'web_search_call','status':'completed','action':{'type':'search','queries':['웹 기록 사례'],'sources':[{'type':'url','url':u} for u in raw]}}]}
        client=Mock();client.responses.create.return_value=response
        original_map={d['url']:d for d in [a,b,*context]};assessment=[]
        def assess(c,t,docs,**kw):
            assessment.append([d['url'] for d in docs]);return [d for d in docs if d['url']!=A]
        with patch('report_pipeline.source_documents.retrieve_document',side_effect=lambda c:copy.deepcopy(original_map[c['url']])),patch.object(gen,'assess_source_documents',side_effect=assess),patch.object(gen,'official_candidates',return_value=[]),patch.object(gen,'discover_external_candidates',return_value=[]):
            rows=gen.research_report_sources(client,'2026-12-31','archive')
        self.assertEqual(1,client.responses.create.call_count);self.assertEqual(6,len(rows))
        self.assertNotIn(A,[d['url'] for d in rows]);self.assertIn(B,[d['url'] for d in rows]);self.assertEqual([B],assessment[-1])

    def test_all_categories_have_two_language_official_guides(self):
        self.assertEqual(set(CATEGORY_CASES),set(CATEGORY_GUIDES))
        for cat in CATEGORY_CASES:
            for lang in ('ko','en'):
                g=official_guidance(cat,lang);self.assertTrue(g['domains']);self.assertTrue(g['record_types'])
        self.assertGreaterEqual(len(official_candidates('웹 아카이빙과 디지털 기억','언어·미디어·지식')),4)
        self.assertEqual([],official_candidates('문장부호의 역사','언어·미디어·지식'))

    def test_official_original_queue_precedes_external_metadata(self):
        client=Mock();client.responses.create.return_value=candidate_response(0,0)
        leads=[{'url':f'https://example.org/{i}','title':f'Original {i}','discovery':'reviewed_official_catalogue'} for i in range(6)]
        with patch.object(gen,'official_candidates',return_value=leads),patch.object(gen,'discover_external_candidates') as metadata,patch.object(gen,'assess_source_documents',side_effect=lambda c,t,d,**kw:d),patch.object(gen,'retrieve_candidates',side_effect=lambda cs,**kw:[document(c,'primary_document' if c['url'].endswith('/5') else 'editorial_report') for c in cs]):
            result=gen.research_report_sources(client,'2026-12-31','archive',category='언어·미디어·지식')
        self.assertEqual(6,len(result));metadata.assert_not_called();self.assertEqual(1,client.responses.create.call_count)

    def test_language_slots_follow_actually_observed_script(self):
        for first_query,expected in [('웹 아카이브 실제 사례','en'),('web archive real project','ko')]:
            client=Mock();first=candidate_response(0,4);first['output'][0]['action']['queries']=[first_query];second=candidate_response(4,2)
            client.responses.create.side_effect=[first,second]
            with patch.object(gen,'official_candidates',return_value=[]),patch.object(gen,'discover_external_candidates',return_value=[]),patch.object(gen,'assess_source_documents',side_effect=lambda c,t,d,**kw:d),patch.object(gen,'retrieve_candidates',side_effect=lambda cs,**kw:[document(c,'primary_document' if c['url'].endswith('/5') else 'editorial_report') for c in cs]):
                result=gen.research_report_sources(client,'2026-12-31','archive',category='언어·미디어·지식')
            self.assertEqual(6,len(result));requests=[json.loads(c.kwargs['input'][1]['content']) for c in client.responses.create.call_args_list]
            self.assertEqual(['ko',expected],[r['query_language_slot'] for r in requests])
            self.assertTrue(all(r['official_search_guidance']['domains'] for r in requests))

    def test_crossref_returns_https_original_locations_bound_to_doi(self):
        payload={'status':'ok','message':{'items':[{'DOI':'10.1234/example','title':['Real original title'],'resource':{'primary':{'URL':'https://publisher.example/article'}},'link':[{'URL':'http://publisher.example/insecure','content-type':'application/pdf'},{'URL':'https://publisher.example/body.pdf','content-type':'application/pdf'},{'URL':'https://publisher.example/signed?token=secret','content-type':'application/pdf'}]}]}}
        with patch.object(external,'fetch_json',return_value=payload):rows=external.crossref_candidates('test')
        self.assertEqual(['https://publisher.example/article','https://publisher.example/body.pdf','https://doi.org/10.1234/example'],[d['url'] for d in rows])
        self.assertEqual({('doi:10.1234/example',)},{candidate_keys(d) for d in rows})
        self.assertTrue(all(d['expected_doi']=='10.1234/example' for d in rows))

    def test_loc_only_documented_public_identifier_namespace(self):
        payload={'results':[{'id':'http://www.loc.gov/item/123/','title':'Example collection record'},{'id':'http://elsewhere.example/item/42/','title':'Untrusted'},{'id':'http://www.loc.gov:99999/item/44/','title':'Invalid port'},{'id':'https://www.loc.gov/search/?token=secret','title':'Not public item'}]}
        with patch.object(external,'fetch_json',return_value=payload):rows=external.loc_candidates('web archive')
        self.assertEqual(1,len(rows));self.assertEqual('https://www.loc.gov/item/123',rows[0]['url']);self.assertNotIn('document_text',rows[0])
