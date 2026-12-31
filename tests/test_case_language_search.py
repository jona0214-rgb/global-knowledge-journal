"""Regression coverage for case-only routing, empty-search fallback and original language."""
from pathlib import Path
import sys
import json
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
import generate_report as gen
from report_pipeline.cache_url import public_url
from report_pipeline.case_evidence import qualified_case
from report_pipeline.source_documents import extract_document, resolve_document_title, finalize_verified_documents
from report_pipeline.source_evidence import discover_candidates, discovery_case_hints, validate_source_bindings, EvidenceError
from report_pipeline.source_qualification import title_identity
from report_pipeline.source_search_policy import language_counts, prioritize_languages
from report_pipeline.text_integrity import decode_html, source_language_group
from test_source_discovery_recovery import candidate_response, document
from test_source_evidence import grounded_report
from test_source_registry import doc, NOW
from report_pipeline.source_registry import cache_entry_result, reuse_entry

KOREAN = "습지의 물 순환과 생태계 보전 활동의 현장 관찰 기록입니다. "
ENGLISH = "Field monitoring documented the observed outcomes of the restoration project. "
JAPANESE = "干潟の調査では水鳥の生息環境を継続して観察した。"

class CaseLanguageTests(unittest.TestCase):
    def test_zero_second_search_urls_runs_fallback_when_eight_context_qualified(self):
        client=Mock()
        client.responses.create.side_effect=[candidate_response(0,12), candidate_response(20,0)]
        fallback=[{"url":"https://example.org/25","title":"Restoration observation report"}]
        calls=[]
        def fetch(candidates, **kwargs):
            calls.append(candidates)
            docs=[]
            for c in candidates:
                direct=c["url"].endswith("/25")
                d=document(c,"primary_document" if direct else "editorial_report")
                d["document_text"]=(ENGLISH if direct else KOREAN)*20
                d["document_metadata"]={"html_language":["en" if direct else "ko"]}
                d["title"]="Restoration observation report" if direct else "습지 생태계 일반 자료"
                docs.append(d)
            return docs
        with patch.object(gen,"retrieve_candidates",side_effect=fetch), \
             patch.object(gen,"assess_source_documents",side_effect=lambda c,t,d,**kw:d), \
             patch.object(gen,"official_candidates",return_value=[]), \
             patch.object(gen,"discover_external_candidates",return_value=fallback) as fallback_call:
            chosen=gen.research_report_sources(client,"2026-12-29","습지 생태계",category="자연·환경·지리")
        self.assertEqual(2,client.responses.create.call_count)
        first, second=[json.loads(c.kwargs["input"][1]["content"]) for c in client.responses.create.call_args_list]
        self.assertEqual("case_discovery",first["search_phase"])
        self.assertEqual("case_only",second["search_phase"])
        self.assertEqual(0,second["missing_context_count"])
        self.assertEqual({"ko":8},second["original_language_groups"])
        self.assertIn("Korean and English",client.responses.create.call_args_list[0].kwargs["input"][0]["content"])
        self.assertEqual([8,1], [len(c) for c in calls])
        fallback_call.assert_called_once()
        self.assertTrue(fallback_call.call_args.kwargs["case_missing"])
        self.assertEqual(1,len(qualified_case(chosen)))
        self.assertEqual({"ko":5,"en":1}, language_counts(chosen))
        self.assertTrue(all(c.kwargs["max_tool_calls"]==3 for c in client.responses.create.call_args_list))

    def test_case_gate_not_bypassed_by_bilingual_context(self):
        client=Mock()
        client.responses.create.side_effect=[candidate_response(0,8),candidate_response(8,3)]
        def fetch(cs,**kw):
            rows=[document(c) for c in cs]
            for i,d in enumerate(rows):
                d["document_text"]=(KOREAN if i%2 else ENGLISH)*20
            return rows
        with patch.object(gen,"retrieve_candidates",side_effect=fetch), \
             patch.object(gen,"assess_source_documents",side_effect=lambda c,t,d,**kw:d), \
             patch.object(gen,"discover_external_candidates",return_value=[]) as alt:
            with self.assertRaises(EvidenceError) as error:
                gen.research_report_sources(client,"2026-12-29","습지")
        self.assertEqual("source_gate_missing_direct",error.exception.code)
        alt.assert_called_once()

    def test_case_leads_from_actual_citation_markdown_title_and_open_page(self):
        text="**CASE 1: Lotus wetland | municipal observation** citation\nUnlabelled observation citation\nCASE: Fabricated | https://invented.example"
        p=text.index("citation")
        q=text.index("citation",p+1)
        response={"status":"completed","output":[
            {"type":"web_search_call","status":"completed","action":{"type":"search",
             "queries":["습지 복원 사례","wetland restoration project"],"sources":[]}},
            {"type":"web_search_call","status":"completed","action":{"type":"open_page","url":"https://official.example/record"}},
            {"type":"message","content":[{"type":"output_text","text":text,"annotations":[
                {"type":"url_citation","url":"https://example.org/a","title":"Wetland","start_index":p,"end_index":p+8},
                {"type":"url_citation","url":"https://example.org/b","title":"Wetland restoration project","start_index":q,"end_index":q+8}]}]}]}
        candidates,stats=discover_candidates(response)
        self.assertEqual({"search":1,"open_page":1},stats["action_types"])
        self.assertEqual({"ko":1,"non_ko_or_other":1},stats["query_script_counts"])
        self.assertEqual(3,len(candidates))
        self.assertIn("Lotus wetland",discovery_case_hints(candidates))
        self.assertNotIn("invented.example",json.dumps(candidates))
        self.assertIn("https://official.example/record",[c["url"] for c in candidates])

    def test_original_language_selection_preserves_case_and_exact_six(self):
        docs=[]
        for i in range(8):
            d=document({"url":f"https://example.org/{i}"}, "primary_document" if i==0 else "editorial_report")
            d["document_text"]=(KOREAN if i<7 else JAPANESE)*20
            d["document_sha256"]=str(i)
            docs.append(d)
        selected=finalize_verified_documents(docs)
        self.assertEqual(6,len(selected))
        self.assertIn(docs[-1]["url"],[d["url"] for d in selected])
        self.assertEqual({"ko":5,"ja":1},language_counts(selected))
        self.assertEqual(docs[0]["url"],qualified_case(selected)[0]["url"])

    def test_candidate_language_slots_are_not_source_proof(self):
        rows=[{"url":f"https://example.org/{i}","title":"한국어 원문 자료의 상세한 사례에 대한 설명 문서"} for i in range(9)]
        english={"url":"https://example.net/a","title":"Wetland restoration field monitoring original record"}
        selected=prioritize_languages(rows+[english],8)
        self.assertIn(english,selected[:8])
        self.assertEqual(len(rows)+1,len(selected))

    def test_cp949_meta_and_foreign_language_strict_decoding(self):
        raw=f'<html lang="ko"><head><meta http-equiv="Content-Type" content="text/html; charset=euc-kr"><title>한국습지학회 원문 기록</title></head><body><p>{KOREAN*20}</p></body></html>'.encode("cp949")
        meta,body=extract_document(raw,"text/html")
        self.assertEqual("한국습지학회 원문 기록",resolve_document_title({},meta,{}))
        self.assertIn(meta["original_encoding"][0],{"euc_kr","cp949"})
        self.assertNotIn("\ufffd",body)
        self.assertEqual("ko",source_language_group({"document_text":body,"document_metadata":meta}))
        jp=f'<html lang="ja"><head><meta charset="shift_jis"><title>干潟の調査結果</title></head><body>{JAPANESE*20}</body></html>'.encode("shift_jis")
        meta,body=extract_document(jp,"text/html")
        self.assertEqual("ja",source_language_group({"document_text":body,"document_metadata":meta}))
        with self.assertRaises(ValueError): decode_html(b"<html>"+b"\xff"*25+b"</html>")

    def test_damaged_title_and_site_only_title_cannot_be_cached(self):
        with self.assertRaises(EvidenceError):
            resolve_document_title({},{"page_title":["(\ufffd\ufffd)한국습지"]},{})
        self.assertEqual("습지 보전 기록",resolve_document_title({},
            {"page_title":["한국습지학회"],"application-name":["한국습지학회"],"identity_heading":["습지 보전 기록"]},{}))
        with self.assertRaises(EvidenceError):
            resolve_document_title({"title":"한국습지학회"},{"page_title":["한국습지학회"],"application-name":["한국습지학회"]},{})
        d=doc(1,True)
        d["title"]="\ufffd broken"
        self.assertEqual("invalid_title_or_publisher",cache_entry_result(d,NOW,100,1)[1])
        d["document_metadata"]={"page_title":["\ufffd broken"]}
        self.assertTrue(title_identity(d)[1])

    def test_public_article_route_requires_complete_selector(self):
        root="https://www.suncheon.go.kr/kr/news/0006/0001"
        valid=root+"?mode=view&seq=67415"
        self.assertEqual(valid,public_url(valid+"&utm_source=chatgpt"))
        for suffix in ("","?seq=67415","?mode=view","?mode=edit&seq=67415",
            "?mode=view&seq=67415&token=x","?mode=view&seq=67415&seq=2"):
            self.assertFalse(public_url(root+suffix))
        self.assertFalse(public_url("https://unrelated.example/kr/news/0006/0001?mode=view&seq=67415"))


    def test_cache_title_and_language_metadata_must_be_fresh(self):
        original=doc(17,True)
        original["document_metadata"]["html_language"]=["en"]
        entry,reason=cache_entry_result(original,NOW,100,1)
        self.assertIsNotNone(entry)
        self.assertIsNotNone(reuse_entry(entry,original))
        fresh=doc(17,True)
        fresh["document_metadata"]["html_language"]=["ko"]
        self.assertIsNone(reuse_entry(entry,fresh))
        fresh["document_metadata"]["html_language"]=["en"]
        fresh["title"]="Different title"
        self.assertIsNone(reuse_entry(entry,fresh))

    def test_foreign_original_cannot_be_disguised_as_korean_quote(self):
        report,evidence=grounded_report()
        report["quotation"].update(source_language="ko",quote="한국어로 작성된 요약",korean_translation=None)
        with self.assertRaisesRegex(EvidenceError,"외국어 원문"):
            validate_source_bindings(report,evidence)
        report["quotation"].update(source_language="en",quote="Original-language summary",korean_translation="한국어 번역")
        validate_source_bindings(report,evidence)

if __name__=="__main__":
    unittest.main()
