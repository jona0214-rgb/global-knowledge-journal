import copy
import hashlib
import json
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import Mock,patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
import generate_report as gen
from report_pipeline.case_reassessment import CaseReviewPacket,new_budget,pick_documents,proof_valid,MAX_REVIEW_CHARS
from report_pipeline.case_evidence import empty_case,has_case,qualified_case
from report_pipeline.document_identity import make_record
from report_pipeline.source_registry import make_entry,reuse_entry
from report_pipeline.cache_url import normalize_cache_url
from test_source_registry import doc,NOW,candidates_response

def original(i, research=False, generic=False):
    d=doc(i)
    title="Oak Marsh restoration project" if not research else "Original field study of Oak Marsh restoration project"
    publisher="Marsh Authority" if not research else "Ecology Journal"
    if generic:
        title=f"General knowledge source {i}"
        text=("This educational introduction describes ecosystems, habitat, general vegetation and environmental principles. "*10)
    elif research:
        text=("Oak Marsh restoration project in 2021 was studied by A. Researcher and the Field Institute. "+
              "This study conducted field measurements in three restored areas under a consistent sampling protocol. "+
              "The field campaign established transects and quadrats; researchers recorded their observations throughout the spring. "+
              "The results documented changes in vegetation and observed differences between the monitored areas. "+
              "The study states important limitations concerning comparisons across different environmental conditions. ")*5
    else:
        text=("Oak Marsh restoration project in 2021 was completed by Marsh Authority. "+
              "Marsh Authority carried out the restoration project in partnership with local agencies. "+
              "Workers restored damaged habitat and installed new water control measures in the designated marsh. "+
              "Monitoring recorded additional habitat following completion, and the authority published the actual results. ")*5
    d.update(title=title,publisher=publisher,kind="scholarly_review" if research else "official_report",
             document_text=text,document_sha256=hashlib.sha256(text.encode()).hexdigest(),
             document_metadata={"citation_title":[title],"citation_journal_title":[publisher],"citation_author":["A. Researcher"] if research else []},
             publisher_identity=make_record(publisher,"journal","citation_journal_title"),source_origins=[],
             qualification_anchor_start=0,qualification_anchor_end=100,anchor_sha256=hashlib.sha256(text[:100].encode()).hexdigest())
    return d

def choose(p,pattern,other=None):
    import re
    return next(k for k,t in p["passages"] if re.search(pattern,t,re.I) and k!=other)

def row(p,research=False):
    case=choose(p,"Oak Marsh")
    origin=choose(p,"carried out|conducted|Field Institute")
    detail=choose(p,"completed|restored|recorded|documented")
    mi=choose(p,"sampling|transects|field measurements") if research else ""
    ri=choose(p,"results documented|observed differences",mi) if research else ""
    return dict(kind="primary_research" if research else p["prior_kind"],role="firsthand",name="Oak Marsh restoration project",
        origin="A. Researcher" if research else "Marsh Authority",reason="case_confirmed",
        case_id=case,origin_id=origin,detail_id=detail,methods_id=mi,results_id=ri)

class CaseReviewTests(unittest.TestCase):
    def test_official_source_case_and_wrong_review_kind_recovered(self):
        docs=[original(1),original(2,research=True)]
        p=CaseReviewPacket(docs,"wetland ecology")
        result,why=p.evaluate({"sources":{"source_1":row(p.packet["source_1"]),"source_2":row(p.packet["source_2"],True)}})
        self.assertEqual(2,len(result),why)
        self.assertTrue(has_case(result))
        self.assertEqual("primary_research",result[1]["kind"])
        for a,b in zip(result,docs):
            self.assertEqual(a["title"],b["title"])
            self.assertEqual(a["anchor_sha256"],b["anchor_sha256"])
            self.assertTrue(proof_valid(a["case_review_proof"],a["kind"],a["case_evidence"],a["document_text"]))
    def test_reject_fabricated_case_cross_source_and_repost(self):
        docs=[original(1),original(2,research=True)]
        p=CaseReviewPacket(docs,"wetlands")
        a=row(p.packet["source_1"]);b=row(p.packet["source_2"],True)
        a["case_id"]=b["case_id"];b["name"]="Invented project"
        out,why=p.evaluate({"sources":{"source_1":a,"source_2":b}})
        self.assertFalse(out);self.assertEqual(1,why["passage_source_mismatch"]);self.assertEqual(1,why["case_name_not_grounded"])
        docs[0]["source_origins"]=[make_record("Different actual issuer","article_origin","body_attribution")]
        p=CaseReviewPacket(docs[:1],"wetlands");out,why=p.evaluate({"sources":{"source_1":row(p.packet["source_1"])}})
        self.assertFalse(out);self.assertEqual(1,why["reposted_original"])
    def test_generic_and_missing_original_methods_remain_context(self):
        b=new_budget()
        self.assertEqual([],pick_documents([original(1,generic=True)],b))
        p=CaseReviewPacket([original(2,research=True)],"wetlands")
        r=row(p.packet["source_1"],True);r["results_id"]=r["methods_id"]
        changes,why=p.evaluate({"sources":{"source_1":r}})
        self.assertFalse(changes);self.assertEqual(1,why["original_methods_results_not_grounded"])
        r=row(p.packet["source_1"],True);r["origin"]="Ecology Journal"
        changes,why=p.evaluate({"sources":{"source_1":r}})
        self.assertFalse(changes);self.assertEqual(1,why["research_origin_is_publisher"])
    def test_cache_stores_and_revalidates_separate_proof(self):
        d=original(1)
        p=CaseReviewPacket([d],"wetlands");changes,_=p.evaluate({"sources":{"source_1":row(p.packet["source_1"])}})
        upgraded=changes[0];entry=make_entry(upgraded,NOW,1,1)
        self.assertIsNotNone(entry);self.assertEqual(upgraded["case_review_proof"],entry["case_review_proof"])
        self.assertTrue(reuse_entry(entry,d))
        malformed=copy.deepcopy(entry);malformed["case_review_proof"]["anchors"]["origin"]["sha256"]="0"*64
        self.assertIsNone(reuse_entry(malformed,d))
    def test_one_reassessment_before_more_search(self):
        docs=[original(i,generic=i!=1) for i in range(1,7)]
        # distinct bodies for dedup; preserve verified original hashes.
        for i,d in enumerate(docs):
            if i:
                d["document_text"]=" ".join(f"Educational domain {i} element {j} concept {j*i*i} describes habitat and environment." for j in range(60))
                d["document_sha256"]=hashlib.sha256(d["document_text"].encode()).hexdigest()
        client=Mock();client.responses.create.side_effect=[candidates_response(range(1,7))]
        def reply(*args,**kwargs):
            if kwargs.get("tools"):return candidates_response(range(1,7))
            packet=json.loads(kwargs["input"][1]["content"])["documents"]
            return SimpleNamespace(id="case-mock",status="completed",output=[],usage=SimpleNamespace(input_tokens=100,output_tokens=20,total_tokens=120),output_text=json.dumps({"sources":{key:row(p) for key,p in packet.items()}}))
        client.responses.create.side_effect=reply
        with patch.object(gen,"retrieve_candidates",side_effect=lambda cs,**kw:[d for c in cs for d in docs if d["url"]==c["url"]]),patch.object(gen,"assess_source_documents",side_effect=lambda c,t,d,**kw:d),patch.object(gen,"discover_external_candidates",return_value=[]) as ext:
            chosen=gen.research_report_sources(client,"2026-12-29","wetlands")
        self.assertEqual(6,len(chosen));self.assertTrue(has_case(chosen))
        self.assertEqual(2,client.responses.create.call_count)
        ext.assert_not_called()
    def test_review_budget_and_packet_integrity(self):
        docs=[original(i,research=bool(i%2)) for i in range(1,12)]
        b=new_budget();selected=pick_documents(docs,b)
        self.assertLessEqual(len(selected),3)
        p=CaseReviewPacket(selected,"wetlands",b["remaining_chars"])
        self.assertLessEqual(p.chars,MAX_REVIEW_CHARS)
        for key,v in p.packet.items():
            for pid,t in v["passages"]:
                self.assertEqual(t,p.index.resolve(key,pid,allowed_ids=p.shown).text)
        b["remaining_requests"]=0
        self.assertFalse(pick_documents(docs,b))
    def test_exact_new_cache_routes_and_secrets(self):
        valid=[
            "https://www.nie.re.kr/nie/bbs/BMSR00029/view.do?boardId=695966857&menuNo=200098",
            "https://www.kci.go.kr/kciportal/landing/article.kci?arti_id=ART003143704",
            "https://www.kci.go.kr/kciportal/ci/sereArticleSearch/ciSereArtiView.kci?sereArticleSearchBean.artiId=ART003143704",
            "https://www.thebk.co.kr/news/articleView.html?idxno=307105"]
        for url in valid:self.assertEqual((url,"public_selector"),normalize_cache_url(url))
        for url in [valid[0].split("&")[0],valid[1].split("?")[0],valid[3]+"&session=secret",valid[3]+"&idxno=12",
                    "https://www.thebk.co.kr/other?idxno=307105","https://www.mcee.go.kr/hg/web/board/read.do%3Bjsessionid%3DTEST?boardId=123"]:
            self.assertFalse(normalize_cache_url(url)[0],url)

if __name__=="__main__":unittest.main()
