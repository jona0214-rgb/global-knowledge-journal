"""Quality-first replay: structural regression, actual incident quantities and
source routing. All API responses are mocked; no paid calls or publication."""
import copy,json,os,unittest
from types import SimpleNamespace
from unittest.mock import Mock,patch

import test_passage_index as f
import test_report_recovery as historic
import generate_report as gen
import run_daily_report as runner
from report_pipeline.passage_index import PassageIndex,PassageChoices,UnsupportedEvidenceError
from report_pipeline.source_fact_cards import (FACETS,NAME_FIELDS,card_schema,decode_cards,
    revalidate_cards,reconcile_named_source_candidates,bind_subject_identities,expand_card_packet)
from report_pipeline.quantity_match import quantities,missing_quantities
from report_pipeline.claim_evidence import validate_claim_batch
from report_pipeline.claim_review_contract import numeric_candidate_ids,evaluate_rows
from report_pipeline.review_contract import planned_writer_packet
from report_pipeline.draft_routes import alias_plan
from report_pipeline.local_repair import repair_slots,can_route

def form(**values):
    return {**dict.fromkeys((*FACETS,*NAME_FIELDS)),**values}

def response(value):
    return SimpleNamespace(id="mock",status="completed",output=[],output_text=json.dumps(value),usage=None)

def source_docs():
    docs=copy.deepcopy(f.DOCS)
    docs[0].update(title="Whychus Creek restoration",document_text=(
       "The Whychus Creek restoration projects reconnected floodplains in 2012 and 2016. "
       "Two years after restoration, active riverbank area was 2.5-fold of the baseline. "
       "Nitrogen removal was not assessed because wetland soils had not matured."))
    docs[1].update(title="Regional climate history",document_text=(
       "An abstract reconstructs paleolakes at a single New Mexico basin. At 25 ka wetland deposits indicated increased groundwater discharge."),
       publisher="Geological Society of America Abstracts with Programs")
    docs[3].update(title="Prime Hook marsh",document_text=(
       "Prime Hook marsh restoration was completed in 2016 and provided more shorebird habitat. No fish abundance results were reported."))
    docs[4].update(title="Kissimmee River",document_text=(
       "The Kissimmee River restoration construction was completed in July 2021. Monitoring continued after construction."))
    return docs

def anchor(index,key,fragment):
    return next(p for p in index.by_source[key] if fragment in p.text)

def alias(choices,key,fragment):
    return next(a for a,(k,pid) in choices.lookup.items() if k==key and fragment in choices.index.by_id[pid].text)

class QualityFirstTests(unittest.TestCase):
    def test_incident_127_char_repair_is_concise_not_fact_approval(self):
        baseline=historic.ReportRecoveryTests().load_validatable_report()
        runner.validate_report_structure(baseline)
        report=copy.deepcopy(baseline)
        sid=next(s for s in report["sections"] if s["id"]=="03-1")
        # Reproduce the observed 127-char failure without storing unpublished draft text.
        sid["body"][0]=sid["body"][0][:127].rstrip()
        if len(sid["body"][0])==126:sid["body"][0]+="."
        self.assertEqual(127,len(sid["body"][0]))
        # The new planned 120–143 character tolerance makes the 127-char
        # original incident structurally eligible even before a repair.
        runner.validate_report_structure(copy.deepcopy(report))
        runner.validate_report_structure(copy.deepcopy(report),semantic_repair_baseline=baseline)
        self.assertNotIn("_claim_audit",report)
        self.assertEqual({("03-1",0)},runner.semantic_repair_short_slots(baseline,report))
        shorter=copy.deepcopy(report);shorter["sections"][3]["body"][0]=sid["body"][0][:105]
        with self.assertRaises(runner.DeepDiveParagraphsNeedRepair):
            runner.validate_report_structure(copy.deepcopy(shorter))
        runner.validate_report_structure(shorter,semantic_repair_baseline=baseline)
        # No blanket waiver of pre-existing bad structure, empty or duplicate text.
        empty=copy.deepcopy(report);next(s for s in empty["sections"] if s["id"]=="03-1")["body"][0]=""
        with self.assertRaises(runner.DeepDiveParagraphsNeedRepair):
            runner.validate_report_structure(empty,semantic_repair_baseline=baseline)
        duplicate=copy.deepcopy(baseline)
        a,b=[s for s in duplicate["sections"] if s["id"] in ("03-1","03-2")]
        a["body"][0]=a["body"][0][:127];b["body"][0]=a["body"][0]
        with self.assertRaises(runner.DeepDiveParagraphsNeedRepair):
            runner.validate_report_structure(duplicate,semantic_repair_baseline=baseline)

    def test_concise_repair_never_bypasses_final_review(self):
        draft=historic.ReportRecoveryTests().load_validatable_report()
        draft["_retrieved_sources"]=copy.deepcopy(f.DOCS)
        topic={"topic":draft["title"],"main_category":"자연·환경·지리","mid_category":"지리","sub_category":"지리"}
        err=UnsupportedEvidenceError("unverified fact",field="section.03-1.0.0",code="missing_evidence")
        def repair(report,evidence,error):
            fixed=copy.deepcopy(report)
            sec=next(x for x in fixed["sections"] if x["id"]=="03-1")
            if len(sec["body"][0])>127:
                sec["body"][0]=sec["body"][0][:127].rstrip()
                if len(sec["body"][0])==126:sec["body"][0]+="."
            return fixed
        with patch.object(runner,"select_topic",return_value=topic), \
             patch.object(gen,"generate_report",return_value=draft), \
             patch.object(gen,"review_report_evidence",side_effect=err) as reviewer, \
             patch.object(gen,"repair_report_claims",side_effect=repair), \
             patch.object(runner,"save_render_publish_report") as save, \
             patch.dict(os.environ,{"REPORT_DATE":"","REPORT_SKIP_EXISTING_DATE":"0","REPORT_VALIDATION_RETRIES":"0"}):
            with self.assertRaises(UnsupportedEvidenceError):
                runner.run_api()
        self.assertEqual(3,reviewer.call_count)
        save.assert_not_called()

    def test_numeric_incident_normalizes_exact_equivalents_only(self):
        source="Two years after restoration, active riverbank area was 2.5-fold of the baseline. The two projects took place in 2012 and 2016."
        self.assertFalse(missing_quantities("복원 2년 후 하천변 면적은 2.5배가 됐다.",[source]))
        self.assertFalse(missing_quantities("2012년과 2016년 사업이 시행됐다.",[source]))
        for wrong in ["복원 3년 후 2.5배 증가", "복원 2년 후 2.5% 증가", "2015년 복원"]:
            with self.subTest(wrong=wrong):self.assertTrue(missing_quantities(wrong,[source]))
        self.assertFalse(missing_quantities("약 2만 5천 년 전",[ "Starting at ~25 ka."]))
        self.assertTrue(missing_quantities("2016년",["The stream was 2016 m long."]))
        self.assertTrue(missing_quantities("2.5배",["The area increased 2.5 percent."]))
        self.assertFalse(missing_quantities("12%",["Twelve percent of the surveyed sample."]))

    def test_quantity_gate_evidence_needed_and_numeric_candidates(self):
        docs=source_docs();idx=PassageIndex(docs)
        text="복원 2년 후 하천변 면적은 2.5배가 됐다."
        unit={"id":"section.04.0.0","group":"section.04.0","text":text,"source_keys":["source_1"],"context":""}
        p=anchor(idx,"source_1","2.5-fold")
        self.assertIn(p.id,numeric_candidate_ids(idx,unit))
        def verdict(u):
            return {"claims":[{"id":u["id"],"kind":"fact","supported":True,"issue":"",
                "anchors":[{"source_key":"source_1","assertion":u["text"],"passage":p.text}]}]}
        self.assertEqual(1,len(validate_claim_batch([unit],docs,verdict(unit))))
        bad={**unit,"text":"복원 2년 후 하천변 면적은 2.5% 증가했다."}
        with self.assertRaises(UnsupportedEvidenceError):validate_claim_batch([bad],docs,verdict(bad))
        # Exact numbers cannot override an actual semantic rejection.
        packet,_=idx.packet(keys={"source_1"});choices=PassageChoices(idx,packet)
        v={"claims":{unit["id"]:{"kind":"fact","status":"unsupported","reason_code":"unsupported_claim","detail":"wrong measured object","passage_ids":[]}}}
        self.assertEqual("unsupported_claim",evaluate_rows(v,choices,[unit],docs,expanded=True).unresolved[unit["id"]]["code"])

    def test_cards_exact_aliases_only_and_missing_facets_explicit(self):
        docs=source_docs();idx=PassageIndex(docs);packet,_=idx.packet();choices=PassageChoices(idx,packet)
        s=card_schema(choices,["source_1"])
        self.assertEqual(set((*FACETS,*NAME_FIELDS)),set(s["properties"]["source_1"]["required"]))
        a=alias(choices,"source_1","Whychus Creek");b=alias(choices,"source_1","2.5-fold")
        other=alias(choices,"source_4","Prime Hook")
        rows={"source_1":form(subject_scope=a,observed_outcome=b,limitation=other,method="invented",
            named_subject_original="Whychus Creek",named_subject_ko="와이추스 크릭")}
        cards,invalid=decode_cards(rows,choices,["source_1"])
        self.assertEqual({"limitation","method"},set(invalid["source_1"]))
        valid=revalidate_cards(idx,cards)
        self.assertIsNone(valid["source_1"]["facets"]["limitation"])
        self.assertIsNone(valid["source_1"]["facets"]["method"])
        self.assertEqual("conference_abstract",valid["source_2"]["document_kind"])
        self.assertEqual("Whychus Creek",valid["source_1"]["named_subject_original"])
        self.assertNotIn("claim_citations",valid)
        # A validated replacement invalidates old subject metadata and exact IDs.
        changed=copy.deepcopy(docs);changed[0]["url"]="https://example.org/replacement"
        self.assertIsNone(revalidate_cards(PassageIndex(changed),cards)["source_1"]["facets"]["subject_scope"])

    def test_writer_card_packet_and_aliases_include_original_limitation(self):
        docs=source_docs();idx=PassageIndex(docs);packet,_=idx.packet();choices=PassageChoices(idx,packet)
        a=alias(choices,"source_1","Nitrogen removal")
        cards,_=decode_cards({"source_1":form(limitation=a)},choices,["source_1"])
        plan=f.plan_for(idx);plan["source_fact_cards"]=revalidate_cards(idx,cards)
        view=planned_writer_packet(idx,plan,"wetland")
        pid=plan["source_fact_cards"]["source_1"]["facets"]["limitation"]
        self.assertIn(pid,dict(view["source_1"]["passages"]))
        wc=PassageChoices(idx,view);wire=alias_plan(plan,wc)
        self.assertEqual(pid,wc.resolve(wire["source_fact_cards"]["source_1"]["facets"]["limitation"]).id)
        compact,_=idx.packet(compact=True,topic="wetland")
        extended=expand_card_packet(idx,compact)
        for key,d in extended.items():
            for pid,txt in d["passages"]:self.assertEqual(txt,idx.resolve(key,pid).text)

    def test_actual_named_scope_misassignment_routes_then_blocks_wrong_anchor(self):
        docs=source_docs();idx=PassageIndex(docs);packet,_=idx.packet();choices=PassageChoices(idx,packet)
        a=alias(choices,"source_5","Kissimmee River")
        rows={"source_5":form(subject_scope=a,current_status=a,
            named_subject_original="Kissimmee River",named_subject_ko="키시미 강")}
        cards,_=decode_cards(rows,choices,["source_5"]);cards=revalidate_cards(idx,cards)
        bind_subject_identities(idx,cards)
        report=f.report_for()
        report["sections"].append({"id":"05","title":"현재 현황","body":["키시미 강 복원 공사가 완료됐다."],"source_keys":["source_4"]})
        report["sections"][0]["body"]=["키시미 강 복원 공사가 완료됐다."]
        changes=reconcile_named_source_candidates(report,idx,cards)
        self.assertEqual([{"field":"section.05.0","candidate":"source_5"}],changes)
        self.assertEqual(["source_4","source_5"],report["sections"][-1]["source_keys"])
        self.assertEqual(["source_1"],report["sections"][0]["source_keys"]) # direct case locked
        text=report["sections"][-1]["body"][0];u={"id":"section.05.0.0","group":"section.05.0","text":text,
            "source_keys":["source_4","source_5"],"context":""}
        def verdict(key,fragment):
            p=anchor(idx,key,fragment)
            return {"claims":[{"id":u["id"],"kind":"fact","supported":True,"issue":"",
                "anchors":[{"source_key":key,"assertion":text,"passage":p.text}]}]}
        with self.assertRaises(UnsupportedEvidenceError) as e:validate_claim_batch([u],docs,verdict("source_4","Prime Hook"))
        self.assertEqual("claim_named_source_mismatch",e.exception.code)
        self.assertEqual(1,len(validate_claim_batch([u],docs,verdict("source_5","Kissimmee River"))))

    def test_general_wrong_source_routing_but_case_locked(self):
        report=f.report_for()
        report["sections"][1]["body"]=["사례를 소개한다."]
        err=UnsupportedEvidenceError("wrong",field="section.01.0.0",code="claim_named_source_mismatch")
        self.assertTrue(can_route(repair_slots(report,err)["section.01.0"]))
        err=UnsupportedEvidenceError("wrong",field="section.04.0.0",code="claim_named_source_mismatch")
        self.assertFalse(can_route(repair_slots(report,err)["section.04.0"]))

    def test_inline_fact_cards_same_planner_request(self):
        docs=source_docs();idx=PassageIndex(docs);plan=f.plan_for(idx);client=Mock()
        def reply(**kw):
            p=json.loads(kw["input"][1]["content"])
            aliases={k:d["passages"][0][0] for k,d in p["documents"].items()}
            fields={field:{"focus":row["focus"],"passage_ids":[aliases[a["source_key"]] for a in row["anchors"]]} for field,row in plan["fields"].items()}
            cards={k:form(subject_scope=a) for k,a in aliases.items()}
            self.assertIn("source_fact_cards",kw["text"]["format"]["schema"]["required"])
            return response({"fields":fields,"source_fact_cards":cards})
        client.responses.create.side_effect=reply
        initial=gen.create_report_evidence_plan(client,"wetland",docs)
        selected,final=gen.ensure_source_usage_plan(client,"wetland",docs,initial)
        self.assertEqual(1,client.responses.create.call_count)
        self.assertEqual(6,len(final["source_fact_cards"]))
        self.assertTrue(all(c["facets"]["subject_scope"] for c in final["source_fact_cards"].values()))
        self.assertEqual(docs,selected)

if __name__=="__main__":unittest.main()
