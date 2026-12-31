"""Reader editorial and case context regressions. No paid API calls."""
import copy,json,sys,unittest
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
from report_pipeline.reader_context import (reader_diagnostics, paragraph_context,
    comparison_payload, comparison_passage_ids, writer_case_context_ids)
from report_pipeline.editorial_quality import visible_internal,editorial_issues,remove_wire_range_citations
from report_pipeline.passage_index import PassageIndex,PassageChoices
from report_pipeline.final_quality import audit_packet,required_checks,required_bindings,report_spans,report_binding_options,quality_schema,decode_quality
from report_pipeline.passage_index import UnsupportedEvidenceError
from report_pipeline.review_budget import RunBudget,BudgetExceeded
from report_pipeline.api_usage import LEDGER
import generate_report as gen

class ReaderContextTests(unittest.TestCase):
    def test_wire_range_and_single_alias_vs_explicit_science(self):
        for s in ("기능을 제공한다(p1~p12).","근거(p1–p12)","p1부터 p12","설명 (p7)","source_1"):
            self.assertTrue(visible_internal(s),s)
        for s in ("스테이지 0(Stage 0)는 복원 목표다.","pH 7.0과 p-value를 비교한다.","암 억제 단백질(p53)은 중요하다.","[1]"):
            self.assertFalse(visible_internal(s),s)
        self.assertTrue(visible_internal("p1",alias_cell=True))

    def test_exact_range_removed_only_from_body_before_audit(self):
        r={"sections":[{"id":"03","source_keys":["source_1"],"body":["기능을 제공한다(p1~p12).","단백질 표본(p1~p12)을 분석했다."]}],
           "sources":[{"title":"Experimental P1-P12", "url":"https://example.org"}],
           "quotation":{"quote":"(p1~p12)","kind":"direct"},
           "_claim_audit":[],"_quality_audit":{},"claim_citations":{}}
        old=copy.deepcopy(r)
        self.assertEqual(["section.03.0"],remove_wire_range_citations(r))
        self.assertEqual("기능을 제공한다.",r["sections"][0]["body"][0])
        self.assertEqual(old["sections"][0]["body"][1],r["sections"][0]["body"][1])
        self.assertEqual(old["sources"],r["sources"]);self.assertEqual(old["quotation"],r["quotation"])
        self.assertNotIn("_quality_audit",r);self.assertNotIn("claim_citations",r)
        self.assertEqual([],remove_wire_range_citations(r))

    def test_original_date_and_distinct_group_scope_retrieval(self):
        filler="The study describes varied ecological characteristics in a regional landscape. "*15
        docs=[{"title":"Same study","document_text":
            "Two restoration projects on Example Creek restored distinct sites in 2012 and 2016. "+filler+
            "Study reaches: Camp Meadow was restored between 2009 and 2012; Canyon Reach 3 was an unrestored control. "+
            "Canyon Reach 4 was restored in 2016 and surveyed in 2018, two years after restoration. "+
            "The study compared the transitional reach with a distinct site restored six years earlier. ", "url":"https://example.org/1"},
            {"title":"Another river","document_text":"A different river was restored in 2012 and 2016. The results were observed six years after restoration. ","url":"https://example.org/2"}]
        idx=PassageIndex(docs)
        u={"id":"section.04.0.0","group":"section.04.0","text":"2012년과 2016년에 서로 다른 구간을 복원했다.","context":"2년 및 6년 경과 구간 비교","source_keys":["source_1"]}
        pid=idx.by_source["source_1"][0].id;prior={u["id"]:{"anchors":[{"source_key":"source_1","passage_id":pid}]}}
        ids=comparison_passage_ids(idx,[u])
        self.assertEqual({"source_1"},set(ids))
        packet=audit_packet(idx,[u],prior);choices=PassageChoices(idx,packet)
        refs=comparison_payload(choices,[u])[u["id"]]["source_1"]
        snippets=" ".join(choices.resolve(a).text for a in refs)
        self.assertIn("2012",snippets);self.assertIn("2016",snippets);self.assertIn("Canyon Reach",snippets)
        self.assertTrue(all(choices.resolve(a).source_key=="source_1" for a in refs))
        plan={"fields":{"04":{"focus":"study reach comparison","anchors":[{"source_key":"source_1","passage_id":pid}]}}}
        self.assertEqual({"source_1"},set(writer_case_context_ids(idx,plan)))

    def test_duplicate_and_context_candidates_not_fact_verdict(self):
        base="복원된 지역은 물과 토양의 상호작용을 바탕으로 다양한 식물의 서식 공간을 제공하고 수변의 생태적 다양성을 높였다. 이 연구는 지역별 환경의 차이를 확인하기 위해 대상 지역을 직접 조사했다. "
        rep={"sections":[{"id":"03-2","title":"원리","source_keys":["source_1"],"body":[base,base+"복원 과정의 개선을 확인했다."]},
                         {"id":"04","title":"사례","source_keys":["source_1"],"body":["스테이지 0 복원 프로젝트가 진행되었다."]}],
             "term_box":{"items":[{"term":"스테이지 0 복원(Stage 0 Restoration)","description":"복원 목표에 관한 설명이다."}]}}
        diag=reader_diagnostics(rep)
        self.assertEqual("section.03-2.1",diag["candidate_duplicate_pairs"][0]["field"])
        self.assertEqual("section.04.0",diag["concept_intro_candidates"][0]["field"])
        self.assertEqual("근거와 비교 및 적용 범위·한계",paragraph_context(rep,"section.03-2.1")["paragraph_role"])
        self.assertTrue(diag["advisory_not_fact_verdict"])
        fixed=copy.deepcopy(rep);fixed["sections"][0]["body"][1]="평가 지표는 조사 위치와 기간, 측정 조건을 함께 고려하여 해석한다. 구체적인 관측값은 동일한 기준하에서 비교해야 한다."
        fixed["sections"][1]["body"][0]="스테이지 0 복원은 목표 상태를 향한 복원이라는 뜻이다. 여러 접근이 가능하다."
        with patch.object(gen,"repair_claim_batch_once",return_value=(fixed,{})) as mock,patch("run_daily_report.validate_report_structure"):
            output,calls=gen.improve_reader_context(rep,[{"title":"test"}])
        self.assertEqual(1,calls);mock.assert_called_once()
        self.assertEqual([],reader_diagnostics(output)["candidate_duplicate_pairs"])
        self.assertEqual([],reader_diagnostics(output)["concept_intro_candidates"])
        self.assertEqual(rep["sections"][0]["body"][0],output["sections"][0]["body"][0])
        self.assertEqual(base,rep["sections"][0]["body"][0])

    def test_table_time_header_must_bind_actual_context(self):
        from test_final_quality import fake_quality_row
        doc={"title":"Restoration comparison","url":"https://example.org/case","document_text":
             "Habitat increased in the transitional study reach two years after restoration. A separate restored site was assessed six years after restoration."}
        idx=PassageIndex([doc]);choices=PassageChoices(idx,idx.packet()[0]);a=next(iter(choices.lookup))
        unit={"id":"table.table_2.0.0","group":"table.table_2.0","text":"서식지 | 증가 | 변화","context":"서로 다른 구간 비교 | 복원 후 2년 | 복원 후 6년","source_keys":["source_1"]}
        self.assertIn("time_and_comparator",required_checks(unit))
        self.assertEqual(["c0"],report_binding_options(unit,"report_time_or_comparison"))
        self.assertEqual(unit["context"],report_spans(unit)["c0"]["text"])
        props=quality_schema(choices,[unit])["properties"]["units"]["properties"][unit["id"]]["anyOf"][0]["properties"]["bindings"]["properties"]
        self.assertEqual(["c0"],props["report_time_or_comparison"]["enum"])
        row=fake_quality_row(unit,a)
        prior={unit["id"]:{"kind":"fact"}}
        _,_,bad=decode_quality({"units":{unit["id"]:row}},choices,[unit],[doc],prior)
        self.assertEqual("quality_unknown_report_span",bad[unit["id"]])
        row["bindings"]["report_time_or_comparison"]="c0"
        good,bad,invalid=decode_quality({"units":{unit["id"]:row}},choices,[unit],[doc],prior)
        self.assertFalse(bad);self.assertFalse(invalid)
        self.assertEqual("context",good[unit["id"]]["binding_proofs"]["report_time_or_comparison"]["scope"])

    def test_budget_checkpoint_defers_unreached_units_for_repair(self):
        from unittest.mock import Mock
        from test_final_quality import scope_fixture,model_response
        report,docs=scope_fixture();cache={};client=Mock();counter=0
        def reply(**kw):
            nonlocal counter
            counter+=1
            if counter==3:raise BudgetExceeded("estimated_token_limit","final_quality_review")
            units=json.loads(kw["input"][1]["content"])["units"]
            return model_response({"units":{u["id"]:{"decision":"revise","reason":"missing_evidence","detail":"existing semantic failure"} for u in units}})
        client.responses.create.side_effect=reply
        with patch.object(gen,"get_openai_client",return_value=client):
            with self.assertRaises(UnsupportedEvidenceError) as stop:
                gen.review_final_quality(report,docs,quality_cache=cache)
        self.assertEqual("missing_evidence",stop.exception.code)
        self.assertTrue(stop.exception.issues);self.assertNotIn("_quality_audit",report)
        self.assertEqual(3,counter)

    def test_final_repair_reserve_persists_after_early_repair(self):
        old=LEDGER.entries
        try:
            b=RunBudget(limit=800000,reserve=60000)
            b.begin_repair(final=False)
            self.assertEqual(60000,b.reserved_for("final_quality_review"))
            LEDGER.entries=[{"total_tokens":740000}]
            with self.assertRaises(BudgetExceeded):b.before("final_quality_review",{"input":"x","max_output_tokens":100})
            b.begin_repair(final=True)
            self.assertEqual(35000,b.reserved_for("claim_repair"))
            b.before("claim_repair",{"input":"x"*1000,"max_output_tokens":3000})
            self.assertEqual(0,b.reserved_for("final_quality_review"))
            b.before("final_quality_review",{"input":"x","max_output_tokens":100})
            LEDGER.entries=[{"total_tokens":799900}]
            with self.assertRaises(BudgetExceeded):b.before("final_quality_review",{"input":"x","max_output_tokens":100})
        finally: LEDGER.entries=old

if __name__=="__main__":unittest.main()
