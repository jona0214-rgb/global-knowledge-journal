import copy
import hashlib
import json
from pathlib import Path
import sys
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
from report_pipeline.document_identity import (html_identity, publisher_proof, metadata_records, valid_publisher_proof,
    source_origins, make_record, org_key, body_publisher_is_explicit)
from report_pipeline.source_documents import extract_document, resolve_document_title, unique_documents, public_evidence
from report_pipeline.source_qualification import QualificationIndex
from report_pipeline.case_evidence import empty_case,has_case
from report_pipeline.source_registry import make_entry,reuse_entry
from test_source_registry import NOW
from test_case_evidence import account

BODY="습지 보전의 원리와 지리적인 조건을 설명하는 교육 자료이다. 관찰의 범위와 제약을 구별하여 서술한다. "*20


def fixture(title, chrome="", attribution="", extra_head="", heading="습지의 기능", index=1):
    raw=f"<html><head><title>{title}</title>{extra_head}</head><body><article><h3>{heading}</h3><p>{BODY}</p>{attribution}</article>{chrome}</body></html>"
    meta,text=extract_document(raw.encode(),"text/html")
    doc={"url":f"https://site{index}.org/article","document_url":f"https://site{index}.org/article",
        "title":resolve_document_title({"title":""},meta,{}),"document_metadata":meta,"document_text":text,
        "document_sha256":hashlib.sha256(text.encode()).hexdigest(),"doi_check":{"status":"no_doi_found"},
        "retrieved_at":NOW.isoformat()}
    return doc


def qualify(d, *, case=None, bad_identity_id=None):
    i=QualificationIndex([d],"습지");p,shown=i.packet()
    k="source_1";pid=p[k]["passages"][0][0]
    decision={"decision":"accept","kind":"primary_document","publisher":p[k]["publisher"] or "Invented Publisher",
              "publisher_identity_id":p[k]["publisher_identity_id"] if bad_identity_id is None else bad_identity_id,
              "publisher_passage_id":"","scope":"습지 교육 자료","evidence_passage_id":pid,"case_evidence":case or empty_case(),
              "case_passage_id":pid if case else "","reason":"accepted"}
    return i.evaluate(p,shown,{"sources":{k:decision}}),p


class IdentityTests(unittest.TestCase):
    def test_six_observed_layouts_recover_identity_without_footer_in_claim_passages(self):
        layouts=[
            ("(사)한국습지환경연합","<header>(사)한국습지환경보존연합</header><footer>상호명: (사)한국습지환경보존연합 | 대표자: 비공개 개인 | 호스팅 제공자: 아임웹 Copyright ⓒ 2026 (사)한국습지환경연합 All rights reserved.</footer>","(사)한국습지환경보존연합",""),
            ("(사)한국습지학회","<footer>법인명: (사)한국습지학회 대표자: 비공개 개인 연락처: 010-1234-5678 Copyright (c) 2023 Korean Wetlands Society. All rights reserved.</footer>","(사)한국습지학회",""),
            ("생명의 땅 습지 | 강릉생태관광협의회","<div class='footer_wrap'>강릉생태관광협의회 (25465) 주소: 비공개 연락처 033-123-1234</div>","강릉생태관광협의회",""),
            ("(사)한국습지환경연합","<footer>법인명: (사)한국습지환경보존연합 대표자: 비공개 개인</footer>","(사)한국습지환경보존연합",""),
            ("(사)한국습지환경보존연합","<header>(사)한국습지환경보존연합</header><footer>상호명: (사)한국습지환경보존연합 사업자등록번호: 123-45-67890</footer>","(사)한국습지환경보존연합",""),
            ("습지의 기능 | 안산갈대습지","<footer>안산갈대습지 주소: 안산시 Copyright by Ansan City Hall. All Rights Reserved.</footer>","Ansan City Hall","<p>&lt;출처 : 우포늪 사이버 생태공원(http://example.org)&gt;</p>"),
        ]
        for index,(title,chrome,expected,attribution) in enumerate(layouts,1):
            with self.subTest(title=title):
                d=fixture(title,chrome,attribution,index=index)
                (accepted,pending,reasons),packet=qualify(d)
                self.assertEqual(1,len(accepted), (reasons,d["document_metadata"]))
                out=accepted["source_1"]
                self.assertEqual(expected,out["publisher"])
                self.assertTrue(valid_publisher_proof(out["publisher_identity"],expected))
                self.assertNotIn(expected,d["document_text"])
                original_body=fixture(title,"",attribution,index=index)
                self.assertEqual(original_body["document_sha256"],d["document_sha256"])
                self.assertTrue(all(expected not in p[1] for p in packet["source_1"]["passages"]))
                dumped=json.dumps(public_evidence([out]),ensure_ascii=False)
                self.assertNotIn("010-1234-5678",dumped)
                self.assertNotIn("비공개 개인",dumped)
                self.assertNotIn("123-45-67890",dumped)
                if attribution:self.assertTrue(source_origins(d))

    def test_known_name_conflicts_and_fake_hidden_or_hosting_identity(self):
        hidden=fixture("습지 자료","<footer hidden>법인명: 가짜기관센터</footer><footer>호스팅 제공자: 외부 호스팅 회사 | 연락처: 010-1234-5678</footer>")
        self.assertEqual((None,""),publisher_proof(hidden))
        spoof=fixture("가짜기관센터","<footer>다른기관</footer>",extra_head='<meta name="application-name" content="가짜기관센터">')
        self.assertEqual((None,""),publisher_proof(spoof))
        conflict=fixture("습지 자료","<footer>법인명: 첫번째학회 | 운영기관: 두번째학회</footer>")
        self.assertEqual((None,"publisher_identity_conflict"),publisher_proof(conflict))
        (accepted,_,why),_=qualify(conflict)
        self.assertFalse(accepted);self.assertEqual(1,why["publisher_identity_conflict"])

    def test_title_bound_jsonld_and_explicit_meta_never_unrelated_organization(self):
        correct='''<script type="application/ld+json">{"@type":"Article","headline":"습지의 기능","publisher":{"@type":"Organization","name":"공식습지센터"}}</script>'''
        bad='''<script type="application/ld+json">{"@graph":[{"@type":"Organization","name":"광고회사"},{"@type":"Article","headline":"전혀 다른 글","publisher":{"name":"가짜회사"}}]}</script>'''
        d=fixture("습지의 기능",extra_head=correct+bad)
        proof,error=publisher_proof(d)
        self.assertEqual("공식습지센터",proof["name"]);self.assertEqual("jsonld_publisher",proof["method"])
        self.assertNotIn("광고회사",json.dumps(metadata_records(d),ensure_ascii=False))
        d=fixture("습지의 기능",extra_head=bad)
        self.assertEqual((None,""),publisher_proof(d))
        d=fixture("습지의 기능",extra_head='<meta name="publisher" content="공식기관">')
        self.assertEqual("html_meta_publisher",publisher_proof(d)[0]["method"])

    def test_kbr_blank_heading_fallback_without_publisher_still_blocked(self):
        d=fixture("",heading="습지보호지역")
        self.assertEqual("습지보호지역",d["title"])
        self.assertEqual((None,""),publisher_proof(d))
        (accepted,_,reason),_=qualify(d)
        self.assertFalse(accepted)
        # A common site masthead alone is replaced by a verified heading.
        d=fixture("(사)한국습지학회","<footer>법인명: (사)한국습지학회</footer>",heading="습지의 중요성")
        self.assertEqual("습지의 중요성",d["title"])

    def test_body_publisher_fallback_needs_explicit_imprint(self):
        self.assertTrue(body_publisher_is_explicit("Wetland Institute","Published by Wetland Institute. This is research."))
        self.assertFalse(body_publisher_is_explicit("Wetland Institute","The Wetland Institute conducted a study in the cited material."))
        self.assertFalse(body_publisher_is_explicit("Other Institute","Publisher: Wetland Institute."))

    def test_identity_id_model_cannot_override_verified_publisher(self):
        d=fixture("습지의 정의","<footer>발행기관: 한국습지학회</footer>")
        (accepted,_,why),_=qualify(d,bad_identity_id="source_99.fake")
        self.assertEqual("한국습지학회",accepted["source_1"]["publisher"])
        self.assertEqual(1,why["publisher_identity_model_mismatch"])
        blank=fixture("습지의 정의")
        (accepted,_,why),_=qualify(blank,bad_identity_id="source_99.fake")
        self.assertFalse(accepted);self.assertEqual(1,why["unverified_publisher_identity_id"])

    def test_source_origin_kept_separate_and_prevents_repost_as_firsthand(self):
        d=fixture("습지 기능 | 안산갈대습지","<footer>Copyright by Ansan City Hall. All Rights Reserved.</footer>",
                  "<p>&lt;출처 : 우포늪 사이버 생태공원(http://example.org)&gt;</p>")
        case={"role":"firsthand","name":"안산습지","origin":"Ansan City Hall"}
        (accepted,_,why),_=qualify(d,case=case)
        out=accepted["source_1"]
        self.assertEqual("Ansan City Hall",out["publisher"])
        self.assertEqual("우포늪 사이버 생태공원",out["source_origins"][0]["name"])
        self.assertEqual("article_origin",out["source_origins"][0]["role"])
        self.assertEqual(empty_case(),out["case_evidence"])
        self.assertEqual(1,why["case_origin_republished"])

    def test_independence_blocks_same_explicit_original_and_legal_alias(self):
        a,b=account(1),account(2)
        origin=make_record("National Wetland Center","article_origin","body_attribution")
        a["source_origins"]=[origin];b["source_origins"]=[origin]
        self.assertFalse(has_case([a,b]))
        b["source_origins"]=[]
        self.assertTrue(has_case([a,b]))
        a["source_origins"]=[]
        a["publisher"]="(사)한국습지학회";b["publisher"]="한국습지학회"
        self.assertFalse(has_case([a,b]))

    def test_near_duplicate_body_mirror_not_counted_as_distinct(self):
        # Synthetic long varied text with slight site-specific changes.
        text=" ".join(f"습지 관측 {i} 지역의 식생과 수문 조건 비교 기록; season {i} water {i*i}" for i in range(180))
        d1=fixture("원래 기사","<footer>법인명: 기관학회</footer>",index=1)
        d2=fixture("복제 기사","<footer>법인명: 기관학회</footer>",index=2)
        d3=fixture("다른 기사","<footer>법인명: 기관학회</footer>",index=3)
        for d,b in ((d1,text),(d2,text+" 다른 사이트 안내"),(d3," ".join(f"예술사 사례 {i} 소재 조형적 특성 시대별 분석 {i*i}" for i in range(180)))):
            d["document_text"]=b;d["document_sha256"]=hashlib.sha256(b.encode()).hexdigest()
        self.assertNotEqual(d1["document_sha256"],d2["document_sha256"])
        self.assertEqual([d1,d3],unique_documents([d1,d2,d3]))

    def test_cache_identity_change_invalidates_even_same_body_digest(self):
        d=fixture("습지의 기능","<footer>법인명: 한국습지학회</footer>")
        (a,_,_),_=qualify(d)
        accepted=a["source_1"]
        entry=make_entry(accepted,NOW,100,1)
        self.assertIsNotNone(entry)
        self.assertIsNotNone(reuse_entry(entry,d))
        changed=fixture("습지의 기능","<footer>법인명: 다른습지학회</footer>")
        self.assertEqual(d["document_sha256"],changed["document_sha256"])
        self.assertIsNone(reuse_entry(entry,changed))
        self.assertEqual("한국습지학회",entry["publisher_identity"]["name"])


if __name__=="__main__":
    unittest.main()
