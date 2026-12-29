from pathlib import Path
import sys
import hashlib
import unittest
from unittest.mock import Mock,patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
from report_pipeline.source_documents import extract_document
from report_pipeline.document_identity import publisher_proof
from report_pipeline.source_evidence import discover_candidates
from report_pipeline.official_sources import official_candidates, identity_for_url
from report_pipeline.source_registry import identity_digest
from test_document_identity import BODY
from test_source_discovery_recovery import document, candidate_response
import generate_report as gen

def make_doc(url,title,chrome,extra="",body=BODY):
    html=f"<html><head><title>{title}</title></head><body>{chrome}<main><h1>Wetland ecology</h1>{body}{extra}</main></body></html>"
    m,t=extract_document(html.encode(),"text/html",document_url=url)
    return {"url":url,"document_url":url,"title":"Wetland ecology","document_metadata":m,"document_text":t,"document_sha256":hashlib.sha256(t.encode()).hexdigest(),"doi_check":{"status":"no_doi_found"}}

class OfficialTests(unittest.TestCase):
    def test_known_chrome_brand_and_alias(self):
        for url,title,chrome,expected in [
            ("https://www.epa.gov/wetlands/a","Wetlands | US EPA","<header><img alt='US EPA'></header>","U.S. Environmental Protection Agency"),
            ("https://www.fws.gov/project/a","Wetlands | U.S. Fish &amp; Wildlife Service","<a href='/' aria-label='U.S. Fish &amp; Wildlife Service'><img alt='U.S. Fish &amp; Wildlife Service'></a>","U.S. Fish & Wildlife Service"),
            ("https://water.usgs.gov/abc","Wetlands | USGS","<header><img alt='USGS'></header>","U.S. Geological Survey"),
            ("https://www.nie.re.kr/nie/a","습지 | 국립생태원","<header><img alt='국립생태원'></header>","국립생태원"),
            ("https://www.sfwmd.gov/our-work/a","Wetlands | SFWMD","<header><img alt='SFWMD'></header>","South Florida Water Management District"),
            ("https://www.coast.noaa.gov/states/a","Wetlands | NOAA Office for Coastal Management","<header><img alt='NOAA Office for Coastal Management'></header>","NOAA Office for Coastal Management")]:
            with self.subTest(url=url):
                d=make_doc(url,title,chrome)
                proof,error=publisher_proof(d)
                self.assertEqual("",error)
                self.assertEqual(expected,proof["name"])
                self.assertEqual("official_site_brand",proof["method"])
                self.assertTrue(d["document_metadata"]["official_identity_evidence"]["chrome_sha256"])
    def test_no_domain_only_hidden_brand_or_subdomain_spoof(self):
        for url,chrome,extra in [
            ("https://www.epa.gov/a","","<p>US EPA</p>"),
            ("https://www.epa.gov/a","<header hidden>US EPA</header>",""),
            ("https://www.epa.gov.evil.example/a","<header>US EPA</header>","")]:
            self.assertIsNone(publisher_proof(make_doc(url,"Wetlands | US EPA",chrome,extra))[0])
        self.assertIsNone(identity_for_url("https://www.epa.gov.evil.example/a"))
    def test_clear_explicit_publisher_conflict_and_repost(self):
        d=make_doc("https://www.epa.gov/a","Wetlands | US EPA","<header>US EPA</header><footer>발행기관: A Institute | 발행기관: B Institute</footer>")
        self.assertEqual((None,"publisher_identity_conflict"),publisher_proof(d))
    def test_brand_metadata_changes_digest(self):
        a=make_doc("https://www.epa.gov/a","Wetlands | US EPA","<header>US EPA</header>")
        b=make_doc("https://www.epa.gov/a","Wetlands | US EPA","<header>US EPA other visible label</header>")
        self.assertNotEqual(identity_digest(a),identity_digest(b))
    def test_real_tool_result_extras_not_prose_or_images(self):
        from openai.types.responses import ResponseFunctionWebSearch
        item=ResponseFunctionWebSearch.model_validate({"id":"ws_test","type":"web_search_call","status":"completed","action":{"type":"search","queries":["wetlands"],"sources":[]},"results":[{"type":"text_result","url":"https://epa.gov/a","title":"Actual"},{"type":"image_result","image_url":"https://evil.example/img"},{"type":"text_result","url":"https://epa.gov/a"},{"type":"text_result","url":"http://unsafe.example"}]})
        rows,stats=discover_candidates({"status":"completed","output":[item,{"type":"message","content":[{"type":"output_text","text":"https://fake.example/a"}]}]})
        self.assertEqual(["https://epa.gov/a"],[x["url"] for x in rows])
        self.assertEqual(3,stats["raw_text_results"]);self.assertEqual(1,stats["duplicate_urls"]);self.assertEqual(1,stats["invalid_urls"])
        self.assertEqual(1,stats["results_present"]);self.assertEqual(1,stats["results_nonempty"])
    def test_catalogue_route_after_zero_and_normal_gate(self):
        candidates=official_candidates("습지 생태계","자연·환경·지리")
        self.assertEqual(12,len(candidates))
        self.assertFalse(official_candidates("소설 문학","역사·문화"))
        client=Mock()
        client.responses.create.return_value=candidate_response(0,0)
        with patch.object(gen,"discover_external_candidates",return_value=[]),patch.object(gen,"retrieve_candidates",side_effect=lambda cs,**kw:[document(c,"primary_document" if "sfwmd" in c["url"] else "editorial_report") for c in cs]),patch.object(gen,"assess_source_documents",side_effect=lambda c,t,d,**kw:d):
            chosen=gen.research_report_sources(client,"2026-12-29","습지 생태계",category="자연·환경·지리")
        self.assertEqual(6,len(chosen));self.assertEqual(1,client.responses.create.call_count)
        self.assertTrue(all(d["discovery"]=="reviewed_official_catalogue" for d in chosen))
