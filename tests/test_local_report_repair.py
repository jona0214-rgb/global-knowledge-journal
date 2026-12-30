import copy
import json
import os
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

import test_passage_index as fixtures
import test_report_recovery as history
import generate_report as gen
import run_daily_report as runner
from report_pipeline.passage_index import PassageIndex, ReviewResponseError, UnsupportedEvidenceError
from report_pipeline.review_contract import whole_choice_schema, decode_whole_choices, planned_writer_packet
from report_pipeline.local_repair import repair_slots, apply_slots
from report_pipeline.claim_evidence import collect_units


class LocalRepairTests(unittest.TestCase):
    def test_whole_contract_rejects_other_source_even_if_real_passage(self):
        index=PassageIndex(fixtures.DOCS)
        report=fixtures.report_for()
        choices,aliases=fixtures.aliases_for(index)
        schema=whole_choice_schema(choices,report)
        four=schema["properties"]["anchors"]["properties"]["04"]["properties"]
        self.assertEqual({"source_1"},set(four))
        self.assertEqual("#/$defs/source_1_passages",four["source_1"]["items"]["$ref"])
        wrong=fixtures.model_whole_for(index,report)
        wrong["anchors"]["04"]["source_1"]=[aliases[index.by_source["source_2"][0].id]]
        with self.assertRaisesRegex(ReviewResponseError,"whole_field_source_mismatch"):
            decode_whole_choices(wrong,choices,report)
        self.assertEqual(fixtures.whole_for(index,report),
                         decode_whole_choices(fixtures.model_whole_for(index,report),choices,report))

    def test_quotation_only_repair_existing_verified_source(self):
        report=fixtures.report_for()
        report["quotation"].update(source_language="en",korean_translation=None,
                                   attribution="Publisher",source_type="research")
        original=copy.deepcopy(report)
        response={"source_type":"research","source_language":"en","quote":"Movement increased by 12%.",
                  "korean_translation":"이동량은 12% 늘었다.","attribution":"Publisher"}
        client=Mock()
        client.responses.create.return_value=SimpleNamespace(id="mock-quote",status="completed",usage=None,output=[])
        with patch.object(gen,"get_openai_client",return_value=client), patch.object(gen,"parse_completed_json",return_value=response):
            fixed=gen.repair_report_quotation(report,fixtures.DOCS)
        self.assertEqual(original,report)
        self.assertEqual({k:v for k,v in original.items() if k!="quotation"},
                         {k:v for k,v in fixed.items() if k!="quotation"})
        self.assertEqual(fixtures.DOCS[0]["url"],fixed["quotation"]["source_url"])
        self.assertEqual(1,client.responses.create.call_count)
        payload=json.loads(client.responses.create.call_args.kwargs["input"][1]["content"])
        self.assertEqual(fixtures.DOCS[0]["document_text"],payload["verified_original"]["document_text"])

    def test_structure_quote_recovery_does_not_rewrite_body(self):
        report=history.ReportRecoveryTests().load_validatable_report()
        report["quotation"].update(source_language="en",korean_translation=None)
        good=copy.deepcopy(report)
        good["quotation"].update(source_language="ko",korean_translation=None)
        with patch.object(gen,"repair_report_quotation",return_value=good) as repair:
            fixed,count=runner.validate_or_repair_structure(report,fixtures.DOCS,retries=0,batch_size=3)
        self.assertEqual(1,count)
        repair.assert_called_once()
        self.assertEqual(report["sections"],fixed["sections"])

    def test_partial_claim_repair_exact_slot_only_and_reject_extra_fields(self):
        report=fixtures.report_for()
        report["sections"][0]["body"][0]="이동량은 15% 늘었다."
        old=copy.deepcopy(report)
        error=UnsupportedEvidenceError("수치 근거 없음",field="section.04.0.0",code="claim_numeric_mismatch")
        slots=repair_slots(report,error)
        self.assertEqual(["section.04.0"],list(slots))
        with self.assertRaises(UnsupportedEvidenceError):
            apply_slots(report,slots,{"section.04.0":"이동량은 12% 늘었다.","source_1":"fabricated"})
        fixed=apply_slots(report,slots,{"section.04.0":"이동량은 12% 늘었다."})
        self.assertEqual(old,report)
        self.assertEqual(old["sections"][1],fixed["sections"][1])
        self.assertEqual(old["sources"],fixed["sources"])
        self.assertEqual("이동량은 12% 늘었다.",fixed["sections"][0]["body"][0])
        with self.assertRaises(UnsupportedEvidenceError):
            repair_slots(report,UnsupportedEvidenceError("unknown",field="not_real"))

    def test_80_percent_length_rule_and_duplicate_block(self):
        report=history.ReportRecoveryTests().load_validatable_report()
        base=copy.deepcopy(report)
        slots=[(s,i) for s in report["sections"] if s["id"] in runner.DEEP_DIVE_SUBSECTIONS for i in range(3)]
        for s,i in slots[:3]:
            s["body"][i]=s["body"][i][:170]
        runner.validate_report_structure(report)
        s,i=slots[3];s["body"][i]=s["body"][i][:170]
        with self.assertRaises(runner.DeepDiveParagraphsNeedRepair) as err:
            runner.validate_report_structure(report)
        self.assertEqual(1,len(err.exception.issues))
        first,second=[s for s in base["sections"] if s["id"] in ("03-1","03-2")]
        first["body"][0]=first["body"][0][:170];second["body"][0]=first["body"][0]
        with self.assertRaises(runner.DeepDiveParagraphsNeedRepair):
            runner.validate_report_structure(base)

    def test_planned_writer_has_six_sources_exact_anchors_and_shorter_input(self):
        docs=copy.deepcopy(fixtures.DOCS)
        for i,d in enumerate(docs):
            d["document_text"]=" ".join(f"Observation {n} from study {i} documents unrelated context and detailed methods for an original comparison with uncertain results." for n in range(130))
        idx=PassageIndex(docs)
        plan=fixtures.plan_for(idx)
        compact=planned_writer_packet(idx,plan,"Observation")
        self.assertEqual(set(idx.documents),set(compact))
        for item in plan["fields"].values():
            for anchor in item["anchors"]:
                self.assertIn(anchor["passage_id"],dict(compact[anchor["source_key"]]["passages"]))
        for key,doc in compact.items():
            for pid,txt in doc["passages"]:
                self.assertEqual(txt,idx.resolve(key,pid).text)
        self.assertLess(len(json.dumps(compact)),len(json.dumps(gen.writer_packet(docs))))

    def test_cached_claims_reused_only_when_full_group_and_original_unchanged(self):
        report=fixtures.report_for()
        evidence=copy.deepcopy(fixtures.DOCS)
        index=PassageIndex(evidence)
        client=Mock()
        client.responses.create.return_value=SimpleNamespace(id="mock-review",status="completed",usage=None,output=[])
        cache={}
        before=collect_units(report)
        with patch.object(gen,"get_openai_client",return_value=client), \
             patch.object(gen,"parse_completed_json",side_effect=[fixtures.model_whole_for(index,report),fixtures.model_claims_v2_for(index,before)]):
            gen.review_report_evidence(report,evidence,review_cache=cache)
        report["sections"][0]["body"][0]="이동량은 12% 증가했다."
        changed=[u for u in collect_units(report) if u["group"]=="section.04.0"]
        client.reset_mock()
        with patch.object(gen,"get_openai_client",return_value=client), \
             patch.object(gen,"parse_completed_json",side_effect=[fixtures.model_whole_for(index,report),fixtures.model_claims_v2_for(index,changed)]):
            gen.review_report_evidence(report,evidence,review_cache=cache)
        calls=client.responses.create.call_args_list
        self.assertEqual(2,len(calls))
        claim_payload=json.loads(calls[1].kwargs["input"][1]["content"])
        self.assertEqual(changed,[{k:v for k,v in u.items() if k!="structural_candidate"} for u in claim_payload["units"]])
        self.assertEqual(len(collect_units(report)),len(report["_claim_audit"]))

    def test_unrepairable_or_repeated_semantic_error_never_publishes(self):
        report=fixtures.report_for()
        report.update(title="Evidence test",category={},_retrieved_sources=copy.deepcopy(fixtures.DOCS))
        topic={"topic":"Evidence test","main_category":"기술·공학","mid_category":"검증","sub_category":"검증"}
        error=UnsupportedEvidenceError("unsupported",field="section.04.0.0",code="claim_numeric_mismatch")
        with patch.object(runner,"load_json",return_value={}),patch.object(runner,"select_topic",return_value=topic), \
             patch.object(runner,"validate_report_structure"),patch.object(runner,"normalize_table_rows",side_effect=lambda r:r), \
             patch.object(gen,"generate_report",return_value=report) as write, \
             patch.object(gen,"review_report_evidence",side_effect=error) as review, \
             patch.object(gen,"repair_report_claims",side_effect=lambda d,e,x:d) as repair, \
             patch.object(runner,"save_render_publish_report") as publish, \
             patch.dict(os.environ,{"REPORT_DATE":"","REPORT_SKIP_EXISTING_DATE":"0","REPORT_VALIDATION_RETRIES":"2"}):
            with self.assertRaises(UnsupportedEvidenceError):
                runner.run_api()
        write.assert_called_once()
        self.assertEqual(2,repair.call_count)
        self.assertEqual(3,review.call_count)
        publish.assert_not_called()

    def test_semantic_repair_revalidates_and_runs_no_full_generation(self):
        report=fixtures.report_for()
        report.update(title="Evidence test",category={},_retrieved_sources=copy.deepcopy(fixtures.DOCS))
        report["sections"][0]["body"][0]="이동량은 15% 늘었다."
        topic={"topic":"Evidence test","main_category":"기술·공학","mid_category":"검증","sub_category":"검증"}
        real_error=UnsupportedEvidenceError("수치 근거 없음",field="section.04.0.0",code="claim_numeric_mismatch")
        def repair(draft,evidence,err):
            slots=repair_slots(draft,err)
            return apply_slots(draft,slots,{"section.04.0":"이동량은 12% 늘었다."})
        with patch.object(runner,"load_json",return_value={}),patch.object(runner,"select_topic",return_value=topic), \
             patch.object(runner,"validate_report_structure"),patch.object(runner,"normalize_table_rows",side_effect=lambda r:r), \
             patch.object(gen,"generate_report",return_value=report) as write, \
             patch.object(gen,"review_report_evidence",side_effect=[real_error,None]) as review, \
             patch.object(gen,"repair_report_claims",side_effect=repair) as repair_mock, \
             patch.object(runner,"save_render_publish_report") as publish, \
             patch.object(runner,"record_generation_timeline",return_value={}), \
             patch.dict(os.environ,{"REPORT_DATE":"","REPORT_SKIP_EXISTING_DATE":"0","REPORT_VALIDATION_RETRIES":"2"}):
            runner.run_api()
        write.assert_called_once()
        repair_mock.assert_called_once()
        self.assertEqual(2,review.call_count)
        publish.assert_called_once()
        self.assertEqual("이동량은 12% 늘었다.",publish.call_args.args[0]["sections"][0]["body"][0])

if __name__=="__main__":
    unittest.main()
