import copy
import socket
import sys
from pathlib import Path
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from report_pipeline.source_documents import (
    EvidenceError, extract_document, public_evidence, public_https_target,
    select_verified_documents, validate_review_anchors, resolve_document_title, finalize_verified_documents,
)

MEERKAT = "In meerkats, moving calls increase group travel speed when more individuals call; the study recorded vocalizations of meerkats."
ELEPHANT = "In free-ranging African elephant family groups, overlapping vocal bouts increased during departures from waterholes."
DOCS = [
    {"url": f"https://example.org/{i}", "title": f"Study {i}", "document_text": MEERKAT if i == 0 else ELEPHANT,
     "document_url": f"https://example.org/{i}", "document_sha256": str(i), "document_metadata": {},
     "retrieved_at": "2026-12-28T00:00:00Z"}
    for i in range(6)
]
ASSESSMENT = {"sources": [
    {"index": i, "kind": "primary_research", "publisher": "Journal", "scope": "Study observations",
     "anchor": d["document_text"],
     "case_evidence": {"role":"firsthand","name":"Elephant family group departures","origin":"Journal"} if i==1 else {"role":"context","name":"","origin":""}} for i, d in enumerate(DOCS)
]}


class DirectSourceTests(unittest.TestCase):
    def test_retail_and_private_addresses_blocked(self):
        with self.assertRaises(EvidenceError):
            public_https_target("https://m.yes24.com/goods/detail/1")
        with patch.object(socket, "getaddrinfo", return_value=[(2, 1, 6, "", ("169.254.169.254", 443))]):
            with self.assertRaises(EvidenceError):
                public_https_target("https://not-public.example/abstract")
        with self.assertRaises(EvidenceError):
            public_https_target("https://example.org:8080/")

    def test_document_text_is_independent_and_excludes_scripts(self):
        data = ("<html><head><title>Original study</title>"
                "<meta name='citation_journal_title' content='Bioacoustics'></head>"
                "<body><script>BAD_SOURCE_INSTRUCTIONS</script><article>" + ELEPHANT * 4 +
                "</article></body></html>").encode()
        metadata, content = extract_document(data, "text/html")
        self.assertEqual(["Bioacoustics"], metadata["citation_journal_title"])
        self.assertIn(ELEPHANT, content)
        self.assertNotIn("BAD_SOURCE_INSTRUCTIONS", content)

    def test_selection_rejects_invented_passage_and_storefront(self):
        verdict = copy.deepcopy(ASSESSMENT)
        verdict["sources"][0]["anchor"] = "Elephant GPS confirmed leadership and direction in real time."
        with self.assertRaises(EvidenceError):
            select_verified_documents(DOCS, verdict)
        verdict = copy.deepcopy(ASSESSMENT)
        verdict["sources"][0]["kind"] = "reject"
        with self.assertRaises(EvidenceError):
            select_verified_documents(DOCS, verdict)

    def test_review_rejects_meerkat_citation_for_elephant_passage(self):
        evidence = select_verified_documents(DOCS, ASSESSMENT)
        report = {"sections": [{"id": "04", "source_keys": ["source_1"]}],
                  "quotation": {"source_url": DOCS[1]["url"]}}
        verdict = {"anchors": [
            {"field": "04", "source_key": "source_1", "passage": ELEPHANT},
            {"field": "quotation", "source_key": "source_2", "passage": ELEPHANT},
        ]}
        with self.assertRaises(EvidenceError):
            validate_review_anchors(report, evidence, verdict)
        report["sections"][0]["source_keys"] = ["source_2"]
        verdict["anchors"][0]["source_key"] = "source_2"
        validate_review_anchors(report, evidence, verdict)
        verdict["anchors"].pop()
        with self.assertRaises(EvidenceError):
            validate_review_anchors(report, evidence, verdict)

    def test_missing_title_from_document_metadata_not_fabricated(self):
        self.assertEqual("Official transcript", resolve_document_title(
            {"url": "https://example.org/record", "title": ""}, {"page_title": ["Official transcript"]}, {}))
        with self.assertRaises(EvidenceError):
            resolve_document_title({"title": ""}, {"page_title": ["Login"]}, {})

    def test_broad_editorial_sources_with_direct_case_required(self):
        verdict = copy.deepcopy(ASSESSMENT)
        for i, source in enumerate(verdict["sources"]):
            source["kind"] = ["professional_explainer", "editorial_report", "reference_work",
                              "documentary_transcript", "authoritative_reference", "firsthand_reporting"][i]
        verdict["sources"][1]["case_evidence"] = {"role":"context","name":"","origin":""}
        verdict["sources"][-1]["case_evidence"] = {"role":"firsthand","name":"Elephant family group departures","origin":"Journal"}
        evidence = select_verified_documents(DOCS, verdict)
        self.assertEqual(6, len(evidence))
        self.assertEqual("professional_explainer", evidence[0]["kind"])
        self.assertEqual("firsthand_reporting", evidence[-1]["kind"])
        report = {"sections": [{"id": "04", "source_keys": ["source_6"]}],
                  "quotation": {"source_url": evidence[5]["url"]}}
        anchors = {"anchors": [{"field": field, "source_key": "source_6", "passage": ELEPHANT}
                               for field in ["04", "quotation"]]}
        validate_review_anchors(report, evidence, anchors)
        verdict["sources"][-1]["kind"] = "editorial_report"
        with self.assertRaises(EvidenceError):
            select_verified_documents(DOCS, verdict)
        evidence[-1]["kind"] = "editorial_report"
        with self.assertRaises(EvidenceError):
            validate_review_anchors(report, evidence, anchors)

    def test_public_audit_excludes_retrieved_text(self):
        result = public_evidence(select_verified_documents(DOCS, ASSESSMENT))
        self.assertNotIn("document_text", result[0])
        self.assertNotIn("document_metadata", result[0])
        self.assertIn("anchor_sha256", result[0])
        self.assertIn("document_sha256", result[0])


if __name__ == "__main__":
    unittest.main()


class UtilityOverlayTests(unittest.TestCase):
    def test_privacy_overlay_never_replaces_real_page_title_or_body(self):
        raw=("<html><head><title>한빛에너지센터</title></head><body><header><img alt='한빛에너지센터'></header>"
             "<div id='commonPrivacyModal' class='hidden fixed inset-0'><h1>개인정보 처리방침</h1><p>UNRELATED_POLICY_DATA</p></div>"
             "<main><h3>건축물 소개</h3><table><tr><th>설립연도</th><td>2012년</td></tr></table><p>"+
             "이 건축물에는 태양광 설비 및 외부 차양이 설치되어 있다. "*10+"</p></main></body></html>").encode()
        url='https://example.org/building'
        m,body=extract_document(raw,'text/html',document_url=url)
        self.assertEqual('건축물 소개',resolve_document_title({'url':url,'title':'misleading'},m,{}))
        self.assertNotIn('UNRELATED_POLICY_DATA',body)
        self.assertIn('설립연도 2012년',body)
    def test_visible_utility_heading_cannot_win_title_but_real_policy_can(self):
        raw=("<html><head><title>한빛에너지센터</title></head><body><header><img alt='한빛에너지센터'></header>"
             "<h1>개인정보 처리방침</h1><main><h3>건축물 소개</h3><p>"+"건축과 환경의 관계를 설명하는 실제 원문 자료다. "*20+"</p></main></body></html>").encode()
        url='https://example.org/building';m,_=extract_document(raw,'text/html',document_url=url)
        self.assertEqual('건축물 소개',resolve_document_title({'url':url,'title':''},m,{}))
        self.assertEqual('개인정보 처리방침',resolve_document_title({'url':'https://example.org/privacy-policy','title':''},{'page_title':['개인정보 처리방침']},{}))
        with self.assertRaises(EvidenceError):resolve_document_title({'url':url,'title':''},{'page_title':['개인정보 처리방침']},{})
