"""Reconstructed regression fixtures from public-source facts; no private
report artifacts or paid API calls. A deliberately false model pass must not
override deterministic contradictions where the code has exact evidence."""
import copy, json, unittest,sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
from unittest.mock import patch
from types import SimpleNamespace
from report_pipeline.claim_context import reference_context,enforce_comparison_context,scope_payload
from report_pipeline.claim_evidence import collect_units,validate_claim_batch
from report_pipeline.source_fact_cards import bind_subject_identities,revalidate_cards,verify_named_claim_scope
from report_pipeline.passage_index import PassageIndex,PassageChoices,UnsupportedEvidenceError
from report_pipeline.final_quality import decode_quality
from report_pipeline.measurement_cards import approved_rows
from report_pipeline.editorial_quality import prepare_reader_editorial,editorial_issues,visible_internal
from report_pipeline.reader_context import reader_diagnostics
from report_pipeline.review_budget import RunBudget,BudgetExceeded
from report_pipeline.api_usage import LEDGER
from test_final_quality import fake_quality_row,approve_fixture_measurements
from test_relation_proof import attempt
import run_daily_report as runner
import generate_report as gen

def doc(title,text,url):
    return {"title":title,"publisher":"Fixture","url":url,"kind":"html","document_text":text}

def u(text,group="section.04.0",scope=None,context=""):
    return {"id":group+".0","group":group,"text":text,"source_keys":scope or ["source_1"],"context":context}

def choose(docs):
    idx=PassageIndex(docs);ch=PassageChoices(idx,idx.packet()[0]);return idx,ch

class ReaderFactConsistency(unittest.TestCase):
    def test_measurement_wrong_label_false_pass_blocked_in_text_and_table(self):
        docs=[doc("Whychus Creek","After two years, the active riparian area expanded 2.5-fold. Vegetation diversity also improved across the restored site.","https://example.org/1")]
        idx,ch=choose(docs)
        approve_fixture_measurements(ch,"active riparian area","활성 하천변 구역 면적")
        rows=list(approved_rows(ch).values());alias=rows[0]["passage_aliases"][0]
        for text,group in [("습지 식생 면적이 2.5배 확대되었다.","section.01.0"),
                           ("식생 면적 | 2.5배 증가","table.table_1.0"),
                           ("활동적 식생 지역이 2.5배 증가했다.","section.04.0"),
                           ("식생 다양성이 2.5배 증가했다.","section.04.0")]:
            unit=u(text,group);row=fake_quality_row(unit,alias,measurement_rows=rows)
            good,bad,invalid=decode_quality({"units":{unit["id"]:row}},ch,[unit],docs,{unit["id"]:{"kind":"fact"}})
            self.assertFalse(good or invalid,(text,bad,invalid))
            self.assertEqual("claim_metric_label_conflict",bad[unit["id"]]["code"])
        unit=u("활성 하천변 구역 면적이 2.5배 확대되었다.")
        row=fake_quality_row(unit,alias,measurement_rows=rows)
        good,bad,invalid=decode_quality({"units":{unit["id"]:row}},ch,[unit],docs,{unit["id"]:{"kind":"fact"}})
        self.assertTrue(good);self.assertFalse(bad or invalid)

    def test_named_candidate_pool_and_anaphora(self):
        docs=[doc("Prime Hook National Wildlife Refuge","The Prime Hook National Wildlife Refuge restored tidal marsh habitat after Hurricane Sandy.","https://example.org/1"),
              doc("Kissimmee River","The Kissimmee River restoration includes 44 miles of historic channel, distinct from other restoration projects.","https://example.org/2")]
        idx,ch=choose(docs)
        cards=revalidate_cards(idx,{})
        bind_subject_identities(idx,cards)
        report={"sections":[{"id":"05","title":"사례","source_keys":["source_1","source_2"],"body":[
              "프라임 훅 국립야생동물 보호구역(Prime Hook National Wildlife Refuge)에서 습지 복원 공사를 실시했다.",
              "복원 작업은 기존 배수로의 형태를 참고했다.",
              "이 복원 사업은 44마일의 하천을 복원했다."]}]}
        unit=next(x for x in collect_units(report) if x["id"]=="section.05.2.0")
        self.assertTrue(reference_context(unit))
        self.assertEqual("source_1",verify_named_claim_scope(unit["text"],{"source_2"},idx.documents,{"source_2":[docs[1]["document_text"]]},antecedent=reference_context(unit)))
        self.assertEqual("source_2",verify_named_claim_scope("프라임 훅 보호구역의 복원 사업",{"source_1","source_2"},idx.documents,{"source_1":[docs[0]["document_text"]],"source_2":[docs[1]["document_text"]]}))
        self.assertEqual("",verify_named_claim_scope("키시미 강의 사업",{"source_2"},idx.documents,{"source_2":[docs[1]["document_text"]]}))
        self.assertEqual("",verify_named_claim_scope("프라임 훅 보호구역과 키시미 강은 서로 다른 복원 사업이다.",{"source_1","source_2"},idx.documents,{"source_1":[docs[0]["document_text"]],"source_2":[docs[1]["document_text"]]}))
        self.assertEqual(["source_2"],scope_payload(unit,{"anchors":[{"source_key":"source_2"}]})["previously_selected_source_keys"])

    def test_goal_used_as_method_even_without_copula(self):
        docs=[doc("Whychus Creek","It is important to note that Stage 0 is a restoration target, not a method. Several distinct approaches are possible for channel restoration.","https://example.org/1")]
        idx,ch=choose(docs)
        for wording in ["스테이지 0 복원 기법이 적용되었다.","'스테이지 0 복원' 기법이 적용되었다.","스테이지 0 복원(Stage 0 restoration) 기법 적용으로 생태계가 회복된다.","스테이지 0(Stage 0) 복원(Stage 0 restoration) 기법 적용"]:
            unit=u(wording)
            from report_pipeline.relation_proof import report_relations
            self.assertTrue(report_relations(unit),wording)
            good,bad,invalid=attempt(docs,ch,unit,next(iter(ch.lookup)))
            self.assertFalse(good or invalid,(wording,bad,invalid))
            self.assertEqual("claim_relation_contradiction",bad[unit["id"]]["code"])
        good,bad,invalid=attempt(docs,ch,u("스테이지 0(Stage 0)는 복원 목표 상태다."),next(iter(ch.lookup)))
        self.assertTrue(good);self.assertFalse(bad or invalid)

    def test_table_distinct_site_not_same_site_time_series(self):
        docs=[doc("Different study sites","Comparisons with a reach restored six years earlier suggested ecological recovery. The observations concern separate sites rather than follow-up.","https://example.org/a")]
        idx,ch=choose(docs);p=next(iter(idx.by_source.values()))[0]
        unit=u("식생 다양성 | 개선 | 안정화","table.table_1.0",context="비교 | 복원 전 | 복원 후 (2년) | 복원 후 (6년)")
        with self.assertRaisesRegex(UnsupportedEvidenceError,"서로 다른 조사 구간"):
            enforce_comparison_context(unit,[p])
        unit["context"]="다른 구간 비교 | 미복원 | 2년 경과 구간 | 6년 경과 구간"
        enforce_comparison_context(unit,[p])

    def test_reference_and_language_regression(self):
        report={"sections":[{"id":"01","title":"배경","body":["홍수퇴적지가 존재한다."]},{"id":"02","title":"개념","body":["물의 흐름을 설명한다."]},{"id":"04","title":"사례","body":["관측을 보고하였다.[^1]"]},{"id":"05","title":"사례","body":["조람 습지와 댄스 서식지를 복원하였다."]}],
                "flow_diagram":{"title":"복원","steps":["스테이지 0 복원 기법 적용","초기사회 복구"],"caption":"설명"}, "quotation":{"kind":"direct_quote","quote":"[^1]"},
                "tables":[]}
        docs=[doc("Floodplain reference","A floodplain is the land adjacent to a river. Original text explains Stage 0 as a restoration target.","https://example.org/1")]
        prepare_reader_editorial(report,docs)
        self.assertNotIn("[^1]",report["sections"][2]["body"][0])
        self.assertEqual("[^1]",report["quotation"]["quote"])
        self.assertIn("범람원",report["sections"][0]["body"][0])
        self.assertTrue(visible_internal("문장[^7]"))
        self.assertIn("reader_translation_fragment",{x["code"] for x in editorial_issues(report)})
        self.assertIn("flow",{x["field"] for x in reader_diagnostics(report)["concept_intro_candidates"]})

    def test_final_repair_independent_calls_and_total_cap(self):
        old=LEDGER.entries
        try:
            LEDGER.entries=[]
            budget=RunBudget(limit=800000,reserve=60000,max_repair_calls=1)
            budget.begin_repair(final=False)
            budget.before("claim_repair",{})
            with self.assertRaises(BudgetExceeded):budget.before("claim_repair",{})
            budget.begin_repair(final=True)
            budget.before("claim_repair",{});budget.before("claim_repair",{})
            with self.assertRaises(BudgetExceeded):budget.before("claim_repair",{})
            LEDGER.entries=[{"total_tokens":799990}]
            with self.assertRaises(BudgetExceeded):budget.before("final_quality_review",{})
        finally:LEDGER.entries=old

    def test_shorter_complete_structure(self):
        from test_report_recovery import ReportRecoveryTests
        report=ReportRecoveryTests().load_validatable_report()
        for s in report["sections"]:
            if s["id"] in runner.DEEP_DIVE_SUBSECTIONS:s["body"]=s["body"][:2]
        runner.validate_report_structure(report)
        self.assertNotIn("_claim_audit",report)
        report["sections"][3]["body"]=report["sections"][3]["body"][:1]
        with self.assertRaises(ValueError):runner.validate_report_structure(report)

    def test_secondary_report_attribution(self):
        from report_pipeline.claim_context import enforce_measurement_context
        source="미국의 한 보고서에 의하면, 0.4 ha 습지에는 6,000 ㎥의 물을 담을 수 있다고 소개한다."
        docs=[doc("습지의 가치",source,"https://example.org/nie")]
        idx,ch=choose(docs)
        p=idx.by_source["source_1"][0]
        unit=u("국립생태원이 6,000㎥ 물 저장을 보고했다.","section.01.0")
        from report_pipeline.measurement_cards import report_occurrences
        q=next(iter(report_occurrences(unit).values()))
        fixed={"metric_original":source[source.index("0.4"):],"metric_start":source.index("0.4")}
        with self.assertRaisesRegex(UnsupportedEvidenceError,"다른 보고서를 인용"):
            enforce_measurement_context(unit,{},fixed,q,p)
        unit["text"]="국립생태원이 인용한 한 보고서는 6,000㎥의 저장 사례를 소개한다."
        enforce_measurement_context(unit,{},fixed,next(iter(report_occurrences(unit).values())),p)

    def test_final_round_is_reached_after_two_general_repairs(self):
        from test_report_recovery import ReportRecoveryTests
        from test_passage_index import DOCS
        import os
        draft=ReportRecoveryTests().load_validatable_report()
        draft["_retrieved_sources"]=copy.deepcopy(DOCS)
        topic={"topic":draft["title"],"main_category":"자연·환경·지리","mid_category":"지리","sub_category":"지리"}
        err=lambda:UnsupportedEvidenceError("test failure",field="section.03-1.0.0",code="missing_evidence")
        calls=[]
        def general(report,evidence,**kw):
            calls.append("general")
            if calls.count("general")<=2:raise err()
            report["_claim_audit"]=[{"test":True}]
        def final(report,evidence,**kw):
            calls.append("final")
            if calls.count("final")==1:raise err()
        def repair(report,evidence,error):
            calls.append("repair")
            return report
        with patch.object(runner,"select_topic",return_value=topic),patch.object(gen,"generate_report",return_value=draft),patch.object(gen,"review_report_evidence",side_effect=general),patch.object(gen,"review_final_quality",side_effect=final),patch.object(gen,"repair_report_claims",side_effect=repair),patch.object(gen,"improve_reader_context",side_effect=lambda r,e:(r,0)),patch.object(runner,"save_render_publish_report") as save,patch.object(runner,"record_generation_timeline",return_value={}),patch.dict(os.environ,{"REPORT_DATE":"","REPORT_SKIP_EXISTING_DATE":"0","REPORT_VALIDATION_RETRIES":"0"}):
            runner.run_api()
        self.assertEqual(["general","repair","general","repair","general","final","repair","general","final"],calls)
        save.assert_called_once() # mocked, no actual publication

    def test_comparison_repair_includes_actual_header_slots(self):
        from report_pipeline.local_repair import repair_slots
        rep={"sources":[{}],"tables":[{"id":"table_1","title":"복원 전후 비교","headers":["기능","복원 후 (2년)","복원 후 (6년)"],"rows":[["식생","증가","안정"]],"caption":"비교"}]}
        error=UnsupportedEvidenceError("comparison",field="table.table_1.0.0",code="claim_comparator_header_conflict")
        slots=repair_slots(rep,error)
        self.assertEqual({"table.table_1.0","table.table_1.header.1","table.table_1.header.2","table.table_1.title"},set(slots))

    def test_parenthetical_original_never_partially_translated(self):
        from report_pipeline.korean_terms import normalize_korean_terms
        d=[doc("Stage 0 restoration","Stage 0 restoration is discussed. Stage 0 is a target, not a method.","https://example.org/1")]
        r={"sections":[{"id":"04","title":"사례","body":["스테이지 0 복원(Stage 0 restoration) 기법 적용"]}]}
        normalize_korean_terms(r,d)
        self.assertIn("(Stage 0 restoration)",r["sections"][0]["body"][0])
        self.assertNotIn("(스테이지",r["sections"][0]["body"][0])
        result=copy.deepcopy(r)
        normalize_korean_terms(r,d)
        self.assertEqual(result,r)
