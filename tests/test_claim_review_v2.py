import copy,json,sys,unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock,patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
import generate_report as gen
from report_pipeline.claim_evidence import collect_units
from report_pipeline.passage_index import PassageIndex,PassageChoices,UnsupportedEvidenceError,ReviewResponseError
from report_pipeline.claim_review_contract import (choice_schema,claim_packet,route_batches,evaluate_rows,structural_candidate,validate_audit_v2)
from report_pipeline.source_evidence import EvidenceError

ORIGINAL="The wetlands field study observed a 12% increase in movement; causation was not established."
DOCS=[{"url":f"https://example.org/{i}","title":f"Original {i}","publisher":"publisher","kind":"editorial_report",
       "document_text":ORIGINAL,"document_metadata":{}} for i in range(1,7)]
TITLE="습지 생태계의 구조와 기능: 인류와 자연이 공존하는 지속가능한 공간"
def unit(uid,text,keys=None,group=None):
    return {"id":uid,"group":group or uid.rsplit(".",1)[0],"text":text,"source_keys":keys or ["source_1"],"context":""}
def result(status="supported",kind="fact",reason="none",passages=None,detail=""):
    return {"kind":kind,"status":status,"reason_code":reason,"detail":detail,"passage_ids":passages or []}
def choices_for(index,units,expanded=True):
    return PassageChoices(index,claim_packet(index,units,expanded=expanded))
def alias_for(choices,key):
    return next(a for a,(k,pid) in choices.lookup.items() if k==key)

class ClaimReviewV2Tests(unittest.TestCase):
    def test_exact_title_regression_and_real_factual_title(self):
        idx=PassageIndex(DOCS)
        title=unit("title.0",TITLE)
        factual=unit("subtitle.0","습지 복원 후 생물 다양성이 50% 증가했다")
        self.assertTrue(structural_candidate(title));self.assertFalse(structural_candidate(factual))
        c=choices_for(idx,[title,factual])
        schema=choice_schema(c,[title,factual])
        def allowed(uid):
            ref=schema["properties"]["claims"]["properties"][uid]["$ref"].split("/")[-1]
            return {branch["properties"]["status"]["enum"][0] for branch in schema["$defs"][ref]["anyOf"]}
        self.assertIn("not_applicable",allowed("title.0"))
        self.assertNotIn("not_applicable",allowed("subtitle.0"))
        ref=schema["properties"]["claims"]["properties"]["title.0"]["$ref"].split("/")[-1]
        by_status={branch["properties"]["status"]["enum"][0]:branch["properties"]["passage_ids"]
                   for branch in schema["$defs"][ref]["anyOf"]}
        self.assertEqual(1,by_status["supported"]["minItems"])
        self.assertEqual(0,by_status["not_applicable"]["maxItems"])
        self.assertNotIn("minItems",by_status["unsupported"])

        label=result("not_applicable","nonclaim","structural_label",detail="Title is a thematic label, not a factual claim.")
        decoded=evaluate_rows({"claims":{"title.0":label,"subtitle.0":label}},c,[title,factual],DOCS,expanded=True)
        self.assertEqual("not_applicable",decoded.passed["title.0"]["verdict"])
        self.assertEqual([],decoded.passed["title.0"]["anchors"])
        self.assertEqual("claim_nonclaim_ineligible",decoded.unresolved["subtitle.0"]["code"])
        validate_audit_v2(title,decoded.passed["title.0"])
        with self.assertRaises(EvidenceError):validate_audit_v2(factual,decoded.passed["title.0"])
        # An assertive causal heading is not an exempt label.
        self.assertFalse(structural_candidate(unit("heading.02.0","습지는 홍수를 방지한다")))

    def test_partial_batch_keeps_valid_and_rejects_wrong_fact_id(self):
        idx=PassageIndex(DOCS)
        title=unit("title.0",TITLE)
        good=unit("section.01.0.0","이동량은 12% 늘었다.")
        bad=unit("section.01.1.0","이동량은 15% 늘었다.")
        wrong_source=unit("section.01.2.0","조사 결과",["source_2"])
        units=[title,good,bad,wrong_source]
        c=choices_for(idx,units)
        rows={title["id"]:result("not_applicable","nonclaim","structural_label"),
              good["id"]:result(passages=[alias_for(c,"source_1")]),
              bad["id"]:result(passages=[alias_for(c,"source_1")]),
              wrong_source["id"]:result(passages=[alias_for(c,"source_1")])}
        decoded=evaluate_rows({"claims":rows},c,units,DOCS,expanded=True)
        self.assertEqual({title["id"],good["id"]},set(decoded.passed))
        self.assertEqual("claim_numeric_mismatch",decoded.unresolved[bad["id"]]["code"])
        self.assertEqual("claim_source_not_allowed",decoded.unresolved[wrong_source["id"]]["code"])

    def test_expansion_only_unresolved_same_batch_and_coverage(self):
        report={"title":TITLE,"sections":[{"id":"01","title":"개념","source_keys":["source_1"],"body":["습지 환경은 수문 조건과 관련된다."]}]}
        docs=copy.deepcopy(DOCS)
        docs[0]["document_text"] += " ".join(f"Distinct additional original observation {i} about hydrological conditions and wetland structure." for i in range(120))
        index=PassageIndex(docs);client=Mock()
        def response(**kw):
            payload=json.loads(kw["input"][1]["content"]);rows={}
            aliases=payload["documents"]["source_1"]["passages"]
            for u in payload["units"]:
                if u["structural_candidate"]:
                    rows[u["id"]]=result("not_applicable","nonclaim","structural_label")
                elif payload["view"]=="compact":
                    rows[u["id"]]=result("insufficient_context","fact","insufficient_context",detail="Need original context")
                else:
                    rows[u["id"]]=result(passages=[aliases[0][0]])
            return SimpleNamespace(id="mock-"+payload["view"],status="completed",output=[],output_text=json.dumps({"claims":rows}),usage=None)
        client.responses.create.side_effect=response
        review_units=[unit("title.0",TITLE),unit("heading.01.0","개념"),unit("section.01.0.0","습지 환경은 수문 조건과 관련된다.")]
        with patch.object(gen,"collect_units",return_value=review_units):
            gen.review_claim_units(client,report,docs,index,review_cache={})
        calls=client.responses.create.call_args_list
        self.assertEqual(2,len(calls))
        first,second=[json.loads(c.kwargs["input"][1]["content"]) for c in calls]
        self.assertEqual(3,len(first["units"]))
        self.assertEqual(["section.01.0.0"],[u["id"] for u in second["units"]])
        self.assertEqual("full",second["view"])
        self.assertEqual(3,len(report["_claim_audit"]))

    def test_thematic_false_failure_retries_label_only_and_does_not_override(self):
        docs=copy.deepcopy(DOCS);index=PassageIndex(docs)
        report={"title":TITLE,"sections":[{"id":"01","title":"개념","source_keys":["source_1"],"body":["이동량은 12% 늘었다."]}]}
        client=Mock()
        def response(**kw):
            payload=json.loads(kw["input"][1]["content"])
            rows={}
            for u in payload["units"]:
                if u["id"]=="title.0":
                    rows[u["id"]]=result("unsupported","nonclaim","structural_label",detail="Title is a thematic label, not a factual claim.")
                elif u["structural_candidate"]:
                    rows[u["id"]]=result("not_applicable","nonclaim","structural_label")
                else:
                    rows[u["id"]]=result(passages=[payload["documents"]["source_1"]["passages"][0][0]])
            return SimpleNamespace(id="mock",status="completed",output=[],output_text=json.dumps({"claims":rows}),usage=None)
        client.responses.create.side_effect=response;cache={}
        review_units=[unit("title.0",TITLE),unit("heading.01.0","개념"),unit("section.01.0.0","이동량은 12% 늘었다.")]
        with patch.object(gen,"collect_units",return_value=review_units),self.assertRaisesRegex(ReviewResponseError,"claim_retry_exhausted"):
            gen.review_claim_units(client,report,docs,index,review_cache=cache)
        self.assertNotIn("_claim_audit",report)
        second=json.loads(client.responses.create.call_args_list[1].kwargs["input"][1]["content"])
        self.assertEqual(["title.0"],[u["id"] for u in second["units"]])
        self.assertEqual(2,sum(isinstance(v,dict) for v in cache.values()))

    def test_full_semantic_failure_partial_audit_preserved(self):
        report={"title":TITLE,"sections":[{"id":"04","title":"사례","source_keys":["source_1"],"body":["이동량은 15% 늘었다."]}]}
        idx=PassageIndex(DOCS);client=Mock()
        def response(**kw):
            payload=json.loads(kw["input"][1]["content"]);rows={}
            for u in payload["units"]:
                rows[u["id"]]=result("not_applicable","nonclaim","structural_label") if u["structural_candidate"] else result(passages=[payload["documents"]["source_1"]["passages"][0][0]])
            return SimpleNamespace(id="mock",status="completed",output=[],output_text=json.dumps({"claims":rows}),usage=None)
        client.responses.create.side_effect=response;cache={}
        review_units=[unit("title.0",TITLE),unit("heading.04.0","사례"),unit("section.04.0.0","이동량은 15% 늘었다.")]
        with patch.object(gen,"collect_units",return_value=review_units),self.assertRaises(UnsupportedEvidenceError) as error:
            gen.review_claim_units(client,report,DOCS,idx,review_cache=cache)
        self.assertEqual("claim_numeric_mismatch",error.exception.code)
        self.assertEqual("section.04.0.0",error.exception.issues[0]["field"])
        self.assertEqual(1,client.responses.create.call_count)
        self.assertEqual(2,sum(isinstance(v,dict) for v in cache.values()))
        self.assertNotIn("_claim_audit",report)

    def test_grouped_compact_packets_keep_exact_originals_and_reduce_fixture(self):
        docs=copy.deepcopy(DOCS)
        for i,d in enumerate(docs):
            d["document_text"]=" ".join(f"Study {i} observation {n} describes habitat structure and methodological context in an original document." for n in range(160))
        idx=PassageIndex(docs)
        for i,d in enumerate(docs,1):
            d["review_anchors"]=[{"field":"01","passage_id":idx.by_source[f"source_{i}"][8].id}]
        units=[]
        for n in range(196):
            if n%5==0:
                keys=[f"source_{i}" for i in range(1,7)]
                text="습지 생태계에 관한 일반적인 연관성을 살펴본다."
            elif n%5==1:
                keys=[f"source_{n%6+1}"]
                text="관측 결과 이동량은 12% 증가했다."
            else:
                keys=[f"source_{n%6+1}",f"source_{(n+1)%6+1}"]
                text="습지의 구조 및 기능을 검토할 수 있다."
            units.append(unit(f"section.01.{n}.0",text,keys))
        old=0
        for start in range(0,len(units),25):
            old+=len(json.dumps(claim_packet(idx,units[start:start+25],expanded=True),ensure_ascii=False))
        new=0
        for batch,expanded in route_batches(units):
            packet=claim_packet(idx,batch,expanded=expanded)
            self.assertEqual({k for u in batch for k in u["source_keys"]},set(packet))
            for k,d in packet.items():
                for pid,txt in d["passages"]:
                    self.assertEqual(txt,idx.resolve(k,pid).text)
            new+=len(json.dumps(packet,ensure_ascii=False))
        print(f"Synthetic claim packet characters {old} -> {new}; reduction {100*(1-new/old):.1f}%")
        self.assertLess(new,old*0.6)

if __name__=="__main__":unittest.main()
