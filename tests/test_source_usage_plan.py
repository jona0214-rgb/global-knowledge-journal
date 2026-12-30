import copy,hashlib,json,unittest
from types import SimpleNamespace
from unittest.mock import Mock,patch

import test_passage_index as f
import generate_report as gen
from report_pipeline.passage_index import PassageIndex,PassageChoices,UnsupportedEvidenceError
from report_pipeline.review_contract import planned_writer_packet
from report_pipeline.source_usage import (derive_usage,decode_usage,draft_coverage,require_draft_coverage,apply_usage_patch,
    replacement_candidates,validate_usage,coverage_tasks)

def without_source(index,key):
    plan=f.plan_for(index)
    for field,item in plan["fields"].items():
        for link in item["anchors"]:
            if link["source_key"]==key:
                link.update(source_key="source_2",passage_id=index.by_source["source_2"][0].id)
    return plan

def api_response(payload,id="mock"):
    return SimpleNamespace(id=id,status="completed",output=[],output_text=json.dumps(payload),usage=None)

class SourceUsagePlanTests(unittest.TestCase):
    def test_all_planned_sources_zero_extra_call(self):
        docs=copy.deepcopy(f.DOCS);idx=PassageIndex(docs);plan=f.plan_for(idx)
        client=Mock()
        selected,result=gen.ensure_source_usage_plan(client,"Movement",docs,plan)
        client.responses.create.assert_not_called()
        self.assertEqual(set(idx.documents),set(result["source_usage"]))
        self.assertEqual(plan["fields"],result["fields"])
        self.assertEqual(docs,selected)

    def test_missing_source_5_only_targeted_plan(self):
        docs=copy.deepcopy(f.DOCS);idx=PassageIndex(docs);plan=without_source(idx,"source_5")
        client=Mock()
        def response(**kw):
            payload=json.loads(kw["input"][1]["content"])
            self.assertEqual(["source_5"],payload["missing_sources"])
            self.assertEqual({"source_5"},set(payload["documents"]))
            pid=payload["documents"]["source_5"]["passages"][0][0]
            return api_response({"assignments":{"source_5":{"decision":"use","field":"05","purpose":"Observation limitations","passage_ids":[pid]}}})
        client.responses.create.side_effect=response
        selected,result=gen.ensure_source_usage_plan(client,"Movement",docs,plan)
        self.assertEqual(1,client.responses.create.call_count)
        self.assertEqual(12,len(result["fields"]))
        self.assertEqual(plan["fields"],result["fields"])
        usage=result["source_usage"]
        self.assertEqual("05",usage["source_5"]["field"])
        self.assertEqual(6,len(usage))
        view=planned_writer_packet(PassageIndex(selected),result,"Movement")
        self.assertIn(usage["source_5"]["passage_ids"][0],dict(view["source_5"]["passages"]))

    def test_invalid_cross_source_plan_id_rejected(self):
        idx=PassageIndex(f.DOCS);packet,_=idx.packet(keys={"source_5","source_6"});choices=PassageChoices(idx,packet)
        wrong=next(a for a,(k,pid) in choices.lookup.items() if k=="source_6")
        good,bad=decode_usage({"assignments":{"source_5":{"decision":"use","field":"05","purpose":"observation","passage_ids":[wrong]}}},choices,["source_5"])
        self.assertEqual({},good);self.assertEqual("source_usage_wrong_source",bad["source_5"])

    def test_real_omission_preflight_blocks_before_paid_whole(self):
        docs=copy.deepcopy(f.DOCS);report=f.report_for()
        report["sections"][1]["source_keys"].remove("source_5")
        idx=PassageIndex(docs);c=draft_coverage(report,idx)
        self.assertEqual(["source_5"],c["missing_sources"])
        self.assertEqual(5,c["used"])
        with self.assertRaises(UnsupportedEvidenceError) as exc:require_draft_coverage(report,idx)
        self.assertEqual("source_5",exc.exception.source_key)
        client=Mock()
        with patch.object(gen,"get_openai_client",return_value=client):
            with self.assertRaises(UnsupportedEvidenceError):gen.review_report_evidence(report,docs)
        client.responses.create.assert_not_called()

    def test_attach_or_append_only_exact_target_source_and_text(self):
        docs=copy.deepcopy(f.DOCS);idx=PassageIndex(docs);report=f.report_for()
        section=report["sections"][1]
        section["body"]=["관찰 연구에서는 이동량이 12% 증가했다."]
        section["source_keys"].remove("source_5")
        old=copy.deepcopy(report)
        plan=f.plan_for(idx)
        usage=derive_usage(plan,idx)
        usage["source_5"]={"field":"01","passage_ids":[idx.by_source["source_5"][0].id],"purpose":"Observation"}
        plan["source_usage"]=usage
        client=Mock()
        def response(**kw):
            payload=json.loads(kw["input"][1]["content"])
            self.assertEqual("source_5",payload["source_key"])
            self.assertEqual("01",payload["field"])
            self.assertEqual({"source_5"},set(payload["documents"]))
            alias=payload["documents"]["source_5"]["passages"][0][0]
            return api_response({"patch":{"action":"attach","paragraph_index":0,"assertion":"이동량이 12% 증가했다.","addition":"","passage_ids":[alias]}})
        client.responses.create.side_effect=response
        fixed=gen.repair_missing_source_usage(client,report,docs,plan)
        self.assertEqual(1,client.responses.create.call_count)
        self.assertEqual(old,report)
        self.assertEqual(old["sections"][0],fixed["sections"][0])
        self.assertEqual(old["sections"][1]["body"],fixed["sections"][1]["body"])
        self.assertEqual(old["sources"],fixed["sources"])
        self.assertEqual(6,require_draft_coverage(fixed,idx)["used"])
        packet,_=idx.packet(keys={"source_5"});choices=PassageChoices(idx,packet)
        alias=next(iter(choices.lookup))
        with self.assertRaises(UnsupportedEvidenceError):
            apply_usage_patch(report,idx,"source_5","01",{"action":"attach","paragraph_index":0,"passage_ids":[alias],"assertion":"없는 근거 주장입니다.","addition":""},choices)
        addition="다만 연구에서 인과관계는 확립되지 않았다."
        appended=apply_usage_patch(report,idx,"source_5","01",{"action":"append","paragraph_index":0,"passage_ids":[alias],"assertion":addition,"addition":addition},choices)
        self.assertEqual(section["body"][0]+" "+addition,appended["sections"][1]["body"][0])
        self.assertEqual(old["sections"][0],appended["sections"][0])

    def test_unusable_or_failed_repair_does_not_force_reference(self):
        docs=copy.deepcopy(f.DOCS);idx=PassageIndex(docs);report=f.report_for()
        report["sections"][1]["source_keys"].remove("source_5")
        plan=f.plan_for(idx);usage=derive_usage(plan,idx)
        usage["source_5"]={"field":"01","passage_ids":[idx.by_source["source_5"][0].id],"purpose":"Observation"}
        plan["source_usage"]=usage
        client=Mock()
        client.responses.create.return_value=api_response({"patch":{"action":"unusable","reason":"No adequate support"}})
        with self.assertRaisesRegex(UnsupportedEvidenceError,"부분 연결 복구 실패"):
            gen.repair_missing_source_usage(client,report,docs,plan)
        self.assertEqual(1,client.responses.create.call_count)
        self.assertNotIn("source_5",report["sections"][1]["source_keys"])

    def test_replacement_only_qualified_distinct_context_and_preserves_case(self):
        topics=["Hydrology infiltration river channels and watershed retention","Vegetation stems canopy cover and soil substrate",
                "Climate seasonal rainfall temperature and groundwater reserves","Wildlife migration population habitat and feeding observations",
                "Sediment erosion mineral deposits and stream morphology","Urban policy environmental regulations and land planning",
                "Coastal tide salinity and estuary circulation biodiversity"]
        docs=[]
        for i,topic in enumerate(topics,1):
            txt=topic+". A detailed independent report documents the observations and limitations."
            doc={"url":f"https://example.org/{i}","document_url":f"https://example.org/{i}",
                 "title":topic,"publisher":"Publisher","kind":"primary_research" if i==1 else "editorial_report",
                 "document_text":txt,"document_sha256":hashlib.sha256(txt.encode()).hexdigest(),
                 "document_metadata":{},"publisher_identity":{"proof":True},
                 "case_evidence":{"role":"firsthand","name":"River study","origin":"Publisher"} if i==1 else {"role":"context","name":"","origin":""}}
            docs.append(doc)
        evidence=docs[:6];idx=PassageIndex(evidence);plan=without_source(idx,"source_5")
        client=Mock()
        def response(**kw):
            payload=json.loads(kw["input"][1]["content"])
            title=payload["documents"]["source_5"]["title"]
            if title==evidence[4]["title"]:
                return api_response({"assignments":{"source_5":{"decision":"not_suitable","reason":"Not directly helpful"}}},"one")
            self.assertEqual(docs[6]["title"],title)
            alias=payload["documents"]["source_5"]["passages"][0][0]
            return api_response({"assignments":{"source_5":{"decision":"use","field":"05","purpose":"Relevant estuary context","passage_ids":[alias]}}},"two")
        client.responses.create.side_effect=response
        with patch("report_pipeline.source_usage.verify_publisher_proof",return_value=True):
            selected,result=gen.ensure_source_usage_plan(client,"River ecology",evidence,plan,pool=docs)
            self.assertEqual([],replacement_candidates(evidence,docs,"source_1",set()))
        self.assertEqual(2,client.responses.create.call_count)
        self.assertEqual(docs[6]["url"],selected[4]["url"])
        self.assertEqual(evidence[0],selected[0])
        self.assertEqual(evidence[5],selected[5])
        self.assertEqual(plan["fields"],result["fields"])
        validate_usage(result["source_usage"],PassageIndex(selected))

if __name__=="__main__":unittest.main()
