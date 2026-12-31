"""Regression for 13:48 live failure. All model output in this file is synthetic."""
import copy,json,unittest
from types import SimpleNamespace
from unittest.mock import Mock,patch
import test_claim_review_v2 as v2
import test_passage_index as fixtures
import test_review_budget_routes as budget
import generate_report as gen
import run_daily_report as runner
from report_pipeline.claim_evidence import collect_units
from report_pipeline.draft_routes import (embed_writer_schema,extract_embedded_routes,decode_routes,route_units,
    refresh_group_routes,resolve_refs)
from report_pipeline.local_repair import repair_slots,repair_wire_property,decode_repair_row
from report_pipeline.passage_index import PassageIndex,PassageChoices,ReviewResponseError

LATEST=[
("section.03-3.2.2","insufficient_context"),
("section.06.1.1","insufficient_context"),("section.06.1.2","insufficient_context"),
("section.03-1.2.0","insufficient_context"),("section.03-1.2.1","insufficient_context"),
("section.03-1.2.2","insufficient_context"),("section.03-1.2.3","insufficient_context"),
("section.03-4.1.0","missing_evidence"),("section.03-4.1.2","missing_evidence"),
("section.03-4.1.3","missing_evidence"),("section.05.0.1","claim_numeric_mismatch"),
("section.05.2.1","claim_numeric_mismatch"),("section.04.2.1","missing_evidence"),("section.04.3.2","insufficient_context")
]
def reply(value):
    return SimpleNamespace(id="mock",status="completed",output=[],output_text=json.dumps(value),usage=None)

class EmbeddedRepairTests(unittest.TestCase):
    def setUp(self):
        self.docs=copy.deepcopy(fixtures.DOCS)
        self.index=PassageIndex(self.docs)
        self.choices=PassageChoices(self.index,self.index.packet()[0])
    def alias(self,key):
        return next(a for a,(k,pid) in self.choices.lookup.items() if k==key)

    def test_writer_wire_schema_has_embedded_evidence_and_no_group_id(self):
        schema=gen.build_api_response_schema(gen.load_json(gen.REPORT_SCHEMA_PATH)["schema"])
        embed_writer_schema(schema,self.choices)
        props=schema["properties"]
        body=props["sections"]["properties"]["01"]["properties"]["body"]["items"]
        self.assertEqual({"text","passage_ids"},set(body["required"]))
        self.assertEqual(4,body["properties"]["passage_ids"]["maxItems"])
        row=props["tables"]["items"]["properties"]["rows"]["items"]
        self.assertEqual({"cells","passage_ids"},set(row["required"]))
        step=props["flow_diagram"]["properties"]["steps"]["items"]
        self.assertEqual({"text","incoming_passage_ids"},set(step["required"]))
        self.assertNotIn("draft_evidence_routes",props)
        self.assertIn("source_1_passages",schema["$defs"])

    def test_extract_routes_from_content_positions_and_preserve_canonical_report(self):
        r=fixtures.report_for()
        r["sections"][0]["body"]=[{"text":"이동량은 12% 늘었다.","passage_ids":[self.alias("source_1")]}]
        r["sections"][1]["body"]=[{"text":"관측 연구다.","passage_ids":[self.alias("source_2")]}]
        r["tables"]=[{"id":"table_1","title":"<표1> 비교","headers":["항목"," 설명"],
            "rows":[{"cells":["이동량","관찰"],"passage_ids":[self.alias("source_3")]}],"caption":"설명"}]
        r["flow_diagram"]={"title":"흐름도","steps":[
            {"text":"A","incoming_passage_ids":[]},
            {"text":"B","incoming_passage_ids":[self.alias("source_1")]},
            {"text":"C","incoming_passage_ids":[self.alias("source_2")]}],
            "caption":{"text":"설명","passage_ids":[self.alias("source_3")]}}
        rows=extract_embedded_routes(r)
        self.assertEqual(6,len(rows))
        self.assertEqual(["이동량은 12% 늘었다."],r["sections"][0]["body"])
        self.assertEqual([["이동량","관찰"]],r["tables"][0]["rows"])
        self.assertEqual(["A","B","C"],r["flow_diagram"]["steps"])
        routes=decode_routes(r,rows,self.choices)
        self.assertEqual({"section.04.0","section.01.0","table.table_1.0","flow"},set(routes))
        narrowed={u["group"]:u for u in route_units(collect_units(r),routes,self.index)}
        self.assertEqual(["source_3"],narrowed["table.table_1.0"]["source_keys"])
        self.assertEqual(["source_1","source_2","source_3"],narrowed["flow"]["source_keys"])

    def test_invalid_hints_preserve_text_and_fall_back(self):
        r=fixtures.report_for()
        r["sections"][0]["body"]=[{"text":"보존할 내용","passage_ids":[self.alias("source_2")]}]
        r["sections"][1]["body"]=[{"text":"유지할 내용","passage_ids":[self.alias("source_2")]*5}]
        rows=extract_embedded_routes(r)
        self.assertEqual(1,len(rows))
        self.assertEqual({},decode_routes(r,rows,self.choices))
        self.assertEqual(["보존할 내용"],r["sections"][0]["body"])
        self.assertEqual(["유지할 내용"],r["sections"][1]["body"])

    def test_fixed_additional_ref_slots_validate_existing_scope(self):
        report=budget.report_for()
        slot=repair_slots(report,budget.err([("section.06.1.0","missing_evidence")]))["section.06.1"]
        prop=repair_wire_property(slot,self.choices,routed=True)
        self.assertEqual({"text","passage_ids","additional_ref_1","additional_ref_2"},set(prop["required"]))
        self.assertEqual(4,prop["properties"]["passage_ids"]["maxItems"])
        row={"text":"이동량은 12% 늘었다.","passage_ids":[self.alias("source_2")],
             "additional_ref_1":self.alias("source_3"),"additional_ref_2":None}
        value,refs,keys=decode_repair_row("section.06.1",slot,row,prop,self.choices)
        self.assertEqual({"source_3"},keys);self.assertEqual(2,len(refs))
        for wrong in ({"text":"수정","additional_passage_ids":["p1"]*5},
                      {**row,"additional_ref_1":"fabricated"},
                      {**row,"additional_ref_1":self.alias("source_2")}):
            with self.assertRaises(ReviewResponseError):
                decode_repair_row("section.06.1",slot,wrong,prop,self.choices)

    def actual_fixture(self):
        r=budget.report_for()
        text="이동량은 15% 늘었다. 이동량은 15% 늘었다. 이동량은 15% 늘었다. 이동량은 15% 늘었다."
        r["sections"] += [{"id":sid,"title":"관측 결과","source_keys":["source_2"],"body":[text]*3} for sid in ("03-3","03-4")]
        return r

    def test_logged_14_issues_eight_slots_repair_retry_preserves_first_batches(self):
        r=self.actual_fixture();before=copy.deepcopy(r);e=budget.err(LATEST)
        slots=repair_slots(r,e)
        self.assertEqual(8,len(slots))
        client=Mock();calls=[];routed_attempt=0
        def mock_response(**kwargs):
            nonlocal routed_attempt
            payload=json.loads(kwargs["input"][1]["content"])
            props=kwargs["text"]["format"]["schema"]["properties"];calls.append(list(props))
            out={}
            for key,prop in props.items():
                if "additional_ref_1" in prop["properties"]:
                    routed_attempt+=1
                    if routed_attempt==1:
                        out[key]={"text":"옛 응답 구조","additional_passage_ids":["p1"]*5}
                        continue
                    out[key]={"text":"이동량은 12% 늘었다.","passage_ids":[],
                        "additional_ref_1":None,"additional_ref_2":None}
                else:
                    out[key]={"text":"이동량은 12% 늘었다.","passage_ids":[]}
            return reply(out)
        client.responses.create.side_effect=mock_response
        with patch.object(gen,"get_openai_client",return_value=client):
            fixed=gen.repair_report_claims(r,self.docs,e)
        self.assertEqual(before,r)
        self.assertEqual(4,len(calls))
        self.assertEqual(["section.06.1"],calls[-1])
        first_by_id={x["id"]:x for x in fixed["sections"]}
        self.assertEqual("이동량은 12% 늘었다.",first_by_id["04"]["body"][2])
        self.assertEqual("이동량은 12% 늘었다.",first_by_id["03-3"]["body"][2])
        self.assertEqual("이동량은 12% 늘었다.",first_by_id["06"]["body"][1])
        print("LATEST STRUCTURE REPLAY: 14 issues, 8 slots, 3 initial mock batches + 1 single-slot retry, all text changes preserved; zero paid calls")

    def test_invalid_row_twice_preserves_good_row_and_retries_only_bad(self):
        r=self.actual_fixture();before=copy.deepcopy(r)
        e=budget.err([("section.06.1.1","missing_evidence"),("section.06.2.1","missing_evidence")])
        client=Mock();calls=[]
        def mock_response(**kwargs):
            props=kwargs["text"]["format"]["schema"]["properties"];calls.append(list(props))
            return reply({key:{"text":"이동량은 12% 늘었다.","passage_ids":[],"additional_ref_1":None,"additional_ref_2":None}
                          if key=="section.06.1" else {"text":"잘못된 값","additional_ref_1":"invented"} for key in props})
        client.responses.create.side_effect=mock_response
        with patch.object(gen,"get_openai_client",return_value=client):
            fixed=gen.repair_report_claims(r,self.docs,e)
        self.assertEqual(2,len(calls));self.assertEqual(["section.06.2"],calls[1])
        self.assertEqual(before,r)
        old=next(x for x in r["sections"] if x["id"]=="06")
        new=next(x for x in fixed["sections"] if x["id"]=="06")
        self.assertEqual("이동량은 12% 늘었다.",new["body"][1])
        self.assertEqual(old["body"][2],new["body"][2])
        self.assertEqual(old["source_keys"],new["source_keys"])

    def test_deep_dive_text_and_route_refreshed_together(self):
        import test_report_recovery as history
        good=history.ReportRecoveryTests().load_validatable_report()
        r=copy.deepcopy(good)
        target=next(s for s in r["sections"] if s["id"]=="03-1")
        target["source_keys"]=["source_1"]
        original=target["body"][0]
        target["body"][0]="짧다."
        with self.assertRaises(runner.DeepDiveParagraphsNeedRepair) as exc:
            runner.validate_report_structure(r)
        allowed=target["source_keys"][0]
        def mock_repair(context,targets):
            self.assertIn("_route_schema",context)
            self.assertEqual({"text","passage_ids"},set(context["_route_schema"]["properties"]["03-1_p1"]["required"]))
            alias=context["retrieved_evidence"][allowed]["passages"][0][0]
            return {"03-1_p1":{"text":original,"passage_ids":[alias]}}
        with patch.object(gen,"generate_paragraph_revisions",side_effect=mock_repair) as repair:
            fixed,count=runner.repair_deep_dive_paragraphs(r,exc.exception,retries=0,batch_size=3,source_evidence=self.docs)
        self.assertEqual(1,count);repair.assert_called_once()
        self.assertEqual(original,next(s for s in fixed["sections"] if s["id"]=="03-1")["body"][0])
        self.assertIn("section.03-1.0",self.docs[0]["draft_claim_routes"])

    def test_small_probe_mock_two_calls_and_valid_contract(self):
        from probe_structured_output import run_probe
        calls=[]
        def respond(stage,schema,instructions,payload,max_output):
            calls.append(stage)
            alias1=payload["originals"]["source_1"]["passages"][0][0]
            alias2=payload["originals"]["source_2"]["passages"][0][0]
            if stage=="writing":
                return {"sections":{"06":{"id":"06","title":"활용","source_keys":["source_1"],
                    "body":[{"text":f"설명 {i}","passage_ids":[alias1]} for i in range(3)]}},
                    "tables":[{"id":"table_1","title":"비교","headers":["항목","관측"],
                    "rows":[{"cells":["자료","설명"],"passage_ids":[alias2]}],"caption":"비교"}],
                    "flow_diagram":{"title":"흐름","steps":[{"text":"A","incoming_passage_ids":[]},
                    {"text":"B","incoming_passage_ids":[alias1]},{"text":"C","incoming_passage_ids":[alias2]}],
                    "caption":{"text":"설명","passage_ids":[alias2]}}}
            return {"section.06.1":{"text":"원문에 있는 사실로 정정","passage_ids":[],
                "additional_ref_1":alias2,"additional_ref_2":None}}
        self.assertTrue(run_probe(self.docs[:2],respond))
        self.assertEqual(["writing","claim_repair"],calls)

    def test_route_refresh_changed_group_only(self):
        r=fixtures.report_for()
        gid="section.04.0";old=decode_routes(r,[{"group_id":gid,"passage_ids":[self.alias("source_1")]}],self.choices)
        self.docs[0]["draft_claim_routes"]=old
        r["sections"][0]["body"][0]="이동량은 12.0% 늘었다."
        stale=route_units(collect_units(r),old,self.index)
        self.assertFalse(any(u.get("route_passage_ids") for u in stale if u["group"]==gid))
        refs=resolve_refs(self.choices,[self.alias("source_1")],{"source_1"},gid)
        refresh_group_routes(r,self.docs,{gid:refs})
        fresh=route_units(collect_units(r),self.docs[0]["draft_claim_routes"],self.index)
        self.assertTrue(any(u.get("route_passage_ids") for u in fresh if u["group"]==gid))
        refresh_group_routes(r,self.docs,{gid:[]})
        self.assertNotIn(gid,self.docs[0]["draft_claim_routes"])

if __name__=="__main__":unittest.main()
