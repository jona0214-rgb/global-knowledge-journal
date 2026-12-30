"""Regression tests for budgeted recovery and exact transient evidence routes.
No external calls or paid model requests."""
import copy,json,unittest
from types import SimpleNamespace
from unittest.mock import Mock,patch

import test_claim_review_v2 as v2
import generate_report as gen
import test_passage_index as fixtures
from report_pipeline.api_usage import LEDGER
from report_pipeline.claim_evidence import collect_units, measurements, percentage_literals
from report_pipeline.claim_review_contract import structural_candidate, numeric_candidate_ids
from report_pipeline.draft_routes import decode_routes,route_units
from report_pipeline.passage_index import PassageIndex,PassageChoices,UnsupportedEvidenceError
from report_pipeline.local_repair import repair_slots,repair_batches,neutralize_labels,prune_optional_sentences,apply_slots
from report_pipeline.review_budget import RunBudget, BudgetExceeded, BudgetedResponses, OPERATION

LATEST_ISSUES=[
("section.03.0.2","missing_evidence"),("section.03.1.2","unsupported_claim"),
("section.03-1.0.0","missing_evidence"),("section.03-1.0.1","missing_evidence"),
("section.03-1.0.2","missing_evidence"),("section.03-1.0.3","missing_evidence"),
("section.03-2.1.1","claim_numeric_mismatch"),("section.06.4.0","missing_evidence"),
("section.06.4.1","missing_evidence"),("section.06.4.2","missing_evidence"),
("section.04.2.0","claim_numeric_mismatch"),("section.04.2.1","claim_numeric_mismatch"),
("heading.05.0","wrong_source"),("section.05.2.0","claim_numeric_mismatch"),
("table.table_1.title.0","unsupported_claim"),("table.table_2.title.0","unsupported_claim"),
("table.table_2.3.0","claim_numeric_mismatch"),("table.table_3.title.0","unsupported_claim"),
("table.table_4.title.0","unsupported_claim")]
def err(issues=LATEST_ISSUES):
    e=UnsupportedEvidenceError("logged regression",field=issues[0][0],code=issues[0][1])
    e.issues=[{"field":uid,"code":code} for uid,code in issues]
    return e
def response(value):
    return SimpleNamespace(id="mock",status="completed",output=[],output_text=json.dumps(value),usage=None)
def report_for():
    r=fixtures.report_for()
    text="이동량은 15% 늘었다. 이동량은 15% 늘었다. 이동량은 15% 늘었다. 이동량은 15% 늘었다."
    r["sections"]=[{"id":sid,"title":"이동량은 15% 늘었다","source_keys":["source_1"] if sid=="04" else ["source_2"],
                    "body":[text]*5} for sid in ("03","03-1","03-2","04","05","06")]
    r["tables"]=[{"id":f"table_{i}","title":f"<표{i}> 이동량 15% 상승","headers":["관찰","결과"],
                  "rows":[["이동량","15% 증가"]]*4,"caption":"관찰 결과","placement_hint":"08" if i==4 else "03"} for i in range(1,5)]
    return r
class BudgetRoutes(unittest.TestCase):
    def test_exact_latest_19_issues_13_slots_no_quantity_abort(self):
        report=report_for();original=copy.deepcopy(report)
        slots=repair_slots(report,err())
        self.assertEqual(13,len(slots))
        repaired,remaining=neutralize_labels(report,slots)
        self.assertEqual(8,len(remaining))
        self.assertEqual("<표4> 더 읽을 거리",repaired["tables"][3]["title"])
        self.assertEqual(report["tables"][3]["rows"],repaired["tables"][3]["rows"])
        self.assertTrue(all(len(b)<=6 for b in repair_batches(remaining)))
        client=Mock()
        def respond(**kw):
            payload=json.loads(kw["input"][1]["content"])
            props=kw["text"]["format"]["schema"]["properties"]
            result={}
            for key,slot in payload["targets"].items():
                text=["이동량","12% 증가"] if isinstance(slot["value"],list) else "이동량은 12% 늘었다."
                result[key]={"text":text,"passage_ids":[]}
                if "additional_ref_1" in props[key]["properties"]:result[key].update(additional_ref_1=None,additional_ref_2=None)
            return response(result)
        client.responses.create.side_effect=respond
        with patch.object(gen,"get_openai_client",return_value=client):
            fixed=gen.repair_report_claims(report,fixtures.DOCS,err())
        self.assertEqual(original,report)
        self.assertEqual(["source_1"],fixed["sections"][3]["source_keys"])
        self.assertEqual(["이동량","12% 증가"],fixed["tables"][1]["rows"][3])
        self.assertEqual("최근 연구 및 동향",fixed["sections"][4]["title"])
        self.assertEqual(5,sum(bool(u.get("editorial_label")) for u in collect_units(fixed)))
        print(f"LATEST LOG REPLAY: 19 issues / 13 slots / 5 neutral labels / {client.responses.create.call_count} mock calls; zero paid calls")

    def test_budget_blocks_before_dispatch_and_preserves_reserve(self):
        ledger=LEDGER.entries
        try:
            LEDGER.entries=[{"total_tokens":334_000}]
            budget=RunBudget(limit=400000,reserve=60000)
            raw=Mock();wrapper=BudgetedResponses(raw,budget)
            token=OPERATION.set("개별 주장 원문 근거 검증")
            try:
                with self.assertRaises(BudgetExceeded):
                    wrapper.create(model="mock",input="x"*2000,max_output_tokens=6000)
                raw.create.assert_not_called()
                budget.repair_started=True
                wrapper.create(model="mock",input="x"*2000,max_output_tokens=6000)
                raw.create.assert_called_once()
            finally:OPERATION.reset(token)
            budget.repair_calls=budget.max_repair_calls
            token=OPERATION.set("주장 부분 복구")
            try:
                with self.assertRaises(BudgetExceeded):wrapper.create(model="mock",input="short",max_output_tokens=100)
            finally:OPERATION.reset(token)
        finally:LEDGER.entries=ledger

    def test_title_ordinals_not_fact_but_numeric_findings_are(self):
        self.assertTrue(structural_candidate(v2.unit("table.table_1.title.0","<표1> 습지 유형 비교")))
        self.assertFalse(structural_candidate(v2.unit("table.table_1.title.0","<표1> 습지 복원 후 다양성 50% 증가")))
        self.assertFalse(structural_candidate(v2.unit("table.table_1.title.0","<표2> 습지 유형 비교")))
        self.assertFalse(structural_candidate(v2.unit("table.table_1.title.0","<표1> 2020년 관측 결과")))

    def test_routes_exact_scope_stale_text_and_all_flow_edges(self):
        report=fixtures.report_for()
        report["flow_diagram"]={"title":"흐름도","steps":["A","B","C"],"caption":"설명"}
        idx=PassageIndex(fixtures.DOCS);choices=PassageChoices(idx,idx.packet()[0])
        get=lambda k:next(a for a,(key,pid) in choices.lookup.items() if key==k)
        rows=[{"group_id":"section.04.0","passage_ids":[get("source_2")]}, # wrong case scope
              {"group_id":"section.01.0","passage_ids":[get("source_2")]},
              {"group_id":"unknown.0","passage_ids":[get("source_1")]},
              {"group_id":"flow.edge.0","passage_ids":[get("source_1")]},
              {"group_id":"flow.edge.1","passage_ids":[get("source_3")]},
              {"group_id":"flow.caption","passage_ids":[get("source_1")]}]
        routes=decode_routes(report,rows,choices)
        self.assertEqual({"section.01.0","flow"},set(routes))
        narrowed={u["group"]:u for u in route_units(collect_units(report),routes,idx)}
        self.assertEqual(["source_2"],narrowed["section.01.0"]["source_keys"])
        self.assertEqual(["source_1","source_3"],narrowed["flow"]["source_keys"])
        self.assertNotIn("flow",decode_routes(report,rows[:-1],choices))
        report["sections"][1]["body"][0]+=" 변경"
        changed={u["group"]:u for u in route_units(collect_units(report),routes,idx)}
        self.assertEqual(5,len(changed["section.01.0"]["source_keys"]))

    def test_narrow_route_rejection_expands_to_original_scope(self):
        report=fixtures.report_for();docs=copy.deepcopy(fixtures.DOCS);idx=PassageIndex(docs)
        choices=PassageChoices(idx,idx.packet()[0])
        alias=next(a for a,(k,p) in choices.lookup.items() if k=="source_2")
        docs[0]["draft_claim_routes"]=decode_routes(report,[{"group_id":"section.01.0","passage_ids":[alias]}],choices)
        unit=next(u for u in collect_units(report) if u["group"]=="section.01.0")
        client=Mock();calls=[]
        def respond(**kw):
            payload=json.loads(kw["input"][1]["content"]);keys=list(payload["documents"]);calls.append(keys)
            vals=v2.result("unsupported","fact","wrong_source",detail="not supported in routed original") if len(keys)==1 else v2.result(passages=[payload["documents"]["source_3"]["passages"][0][0]])
            return response({"claims":{unit["id"]:vals}})
        client.responses.create.side_effect=respond
        with patch.object(gen,"collect_units",return_value=[unit]):
            gen.review_claim_units(client,report,docs,idx,review_cache={})
        self.assertEqual(["source_2"],calls[0])
        self.assertEqual(set(unit["source_keys"]),set(calls[1]))
        self.assertEqual("source_3",report["_claim_audit"][0]["anchors"][0]["source_key"])

    def test_all_202_claims_19_unresolved_then_cache_reuse(self):
        failing=dict(LATEST_ISSUES)
        units=[v2.unit(uid,"이동량은 15% 늘었다." if code=="claim_numeric_mismatch" else "관측 설명",
                       ["source_1"]) for uid,code in LATEST_ISSUES]
        units.extend(v2.unit(f"section.02.{i}.0","이동량은 12% 늘었다.",["source_1"]) for i in range(183))
        docs=copy.deepcopy(v2.DOCS);idx=PassageIndex(docs);client=Mock();cache={};asked=[]
        first=True
        def respond(**kw):
            payload=json.loads(kw["input"][1]["content"]);rows={}
            for u in payload["units"]:
                uid=u["id"];asked.append(uid)
                if first and uid in failing and failing[uid]!="claim_numeric_mismatch":
                    rows[uid]=v2.result("unsupported","fact","missing_evidence",detail="no proof")
                else:rows[uid]=v2.result(passages=[payload["documents"]["source_1"]["passages"][0][0]])
            return response({"claims":rows})
        client.responses.create.side_effect=respond
        with patch.object(gen,"collect_units",return_value=units),self.assertRaises(UnsupportedEvidenceError) as e:
            gen.review_claim_units(client,{},docs,idx,review_cache=cache)
        self.assertEqual(19,len(e.exception.issues));self.assertEqual(202,len(set(asked)))
        self.assertEqual(183,sum(isinstance(v,dict) for v in cache.values()))
        first=False;asked.clear()
        fixed=[{**u,"text":"이동량은 12% 늘었다."} if u["id"] in failing else u for u in units]
        r={}
        with patch.object(gen,"collect_units",return_value=fixed):
            gen.review_claim_units(client,r,docs,idx,review_cache=cache)
        self.assertEqual(set(failing),set(asked));self.assertEqual(202,len(r["_claim_audit"]))
        print("LATEST COVERAGE REPLAY: 202/202 synthetic audit, 183 unchanged reused, 19 corrected")

    def test_flow_repair_preserves_title_step_count_and_other_fields(self):
        r=fixtures.report_for()
        r["flow_diagram"]={"title":"습지 흐름도","steps":["A","B","C","D"],"caption":"설명"}
        slots=repair_slots(r,err([("flow.0","missing_evidence")]))
        fixed=apply_slots(r,slots,{"flow":["A","B","C","E","보완 설명"]})
        self.assertEqual(r["flow_diagram"]["title"],fixed["flow_diagram"]["title"])
        self.assertEqual(4,len(fixed["flow_diagram"]["steps"]))
        self.assertEqual(r["sections"],fixed["sections"])

    def test_numeric_reselection_requires_independent_response(self):
        docs=copy.deepcopy(v2.DOCS)
        docs[0]["document_text"]=" ".join(f"Observation {i} concerns environmental research without a quantitative result." for i in range(140))+" The observed movement increased by 12% under the specified study conditions."
        idx=PassageIndex(docs);u=v2.unit("section.04.0.0","이동량은 12% 늘었다.")
        client=Mock();count=0
        def respond(**kw):
            nonlocal count
            count+=1
            payload=json.loads(kw["input"][1]["content"]);passages=payload["documents"]["source_1"]["passages"]
            alias=passages[0][0] if count==1 else next(alias for alias,text in passages if "12%" in text)
            return response({"claims":{u["id"]:v2.result(passages=[alias])}})
        client.responses.create.side_effect=respond
        report={}
        with patch.object(gen,"collect_units",return_value=[u]):
            gen.review_claim_units(client,report,docs,idx,review_cache={})
        self.assertEqual(2,count);self.assertEqual("supported",report["_claim_audit"][0]["verdict"])

    def test_exact_decimal_spelling_not_conversion(self):
        self.assertEqual(measurements("12.0% 증가"),measurements("12% 증가"))
        self.assertEqual({"12"},percentage_literals("12.00 percent"))
        self.assertNotEqual(measurements("12% 증가"),measurements("0.12% 증가"))

    def test_numeric_candidates_are_hints_not_approval(self):
        docs=copy.deepcopy(v2.DOCS);idx=PassageIndex(docs)
        good=v2.unit("section.04.0.0","이동량 12% 증가");bad=v2.unit("section.04.0.0","이동량 15% 증가")
        self.assertTrue(numeric_candidate_ids(idx,good))
        self.assertFalse(numeric_candidate_ids(idx,bad))
        client=Mock()
        client.responses.create.return_value=response({"claims":{bad["id"]:v2.result(passages=["p1"])}})
        with patch.object(gen,"collect_units",return_value=[bad]),self.assertRaises(UnsupportedEvidenceError):
            gen.review_claim_units(client,{},docs,idx,review_cache={})

    def test_final_prune_only_exact_optional_sentence(self):
        r=report_for()
        r["sections"][5]["body"][0]="확인된 설명을 보존한다. "+"근거가 있는 설명을 충분히 유지한다 "*12+". 이동량은 15% 늘었다."
        units=[u for u in collect_units(r) if u["group"]=="section.06.0"]
        bad=units[-1]
        slots=repair_slots(r,err([(bad["id"],"claim_numeric_mismatch")]))
        fixed,remain=prune_optional_sentences(r,slots)
        self.assertFalse(remain)
        self.assertNotIn("15%",fixed["sections"][5]["body"][0])
        self.assertEqual(r["sections"][3],fixed["sections"][3])

if __name__=="__main__":unittest.main()
