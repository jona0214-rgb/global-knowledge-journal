"""Regression for 12/29 auto-passed private draft's escaped defects.
Synthetic responses never substitute for paid/live factual review."""
import copy,json,unittest
from types import SimpleNamespace
from unittest.mock import Mock,patch

import test_passage_index as f
import test_quality_first_p0 as q
import generate_report as gen
from report_pipeline.passage_index import PassageIndex,PassageChoices,UnsupportedEvidenceError
from report_pipeline.editorial_quality import (english_prose,strip_redundant_alias_columns,editorial_issues,require_editorial_quality)
from report_pipeline.source_fact_cards import revalidate_cards,bind_subject_identities,reconcile_named_source_candidates
from report_pipeline.final_quality import (required_checks,quality_schema,decode_quality,quality_manifest,
    verify_quality_manifest,reconcile_audited_source_scope,risk_units,REFS,CHECKS,BINDINGS,required_bindings)
from report_pipeline.claim_evidence import collect_units,validate_claim_batch,citation_groups,refresh_source_usage_notes
from report_pipeline.source_evidence import EvidenceError
from report_pipeline.local_repair import repair_slots,repair_wire_property,decode_repair_row

EN="Wetland restoration assessment involves collecting data before and after restoration and comparing predicted ecological changes with observed results."
KO="습지 복원은 사업 전후의 관측 자료를 비교하여 수문 조건과 식생 변화가 계획된 목표와 일치하는지 살펴보는 과정이다."

def model_response(obj):
    return SimpleNamespace(id="mock",status="completed",output=[],output_text=json.dumps(obj),usage=None)

def fake_quality_row(u,alias,original="",measurement_rows=()):
    # Synthetic reviewer; exact snippets must be present even in mocked proof.
    needed=required_bindings(u)
    bindings={k:(("r0" if k.startswith("report_") else alias) if k in needed else None) for k in BINDINGS}
    row={"decision":"pass","checks":{k:"match" if k in required_checks(u) else "not_applicable" for k in CHECKS},
            "bindings":bindings,**dict(zip(REFS,[alias,None,None,None]))}
    from report_pipeline.measurement_cards import report_occurrences
    qs=report_occurrences(u)
    if qs:
        row["quantity_bindings"]={qid:next(c["occurrence_id"] for c in measurement_rows if alias in c["passage_aliases"] and (c["quantity_type"],c["value"])==(q["kind"],q["value"])) for qid,q in qs.items()}
    return row

def approve_fixture_measurements(choices,phrase,ko):
    from report_pipeline.measurement_cards import candidates,decode_measurements,bind_inventory,approved_rows
    rows=candidates(choices,limit_per_source=100)
    values=[{"occurrence_id":oid,"metric_clause_id":c["numeric_clause_id"],"metric_ko":ko,"context_clause_id":None,"time_clause_id":None,"comparator_clause_id":None,"result_status":"observed"} for oid,c in rows.items() if phrase in c["clause"]]
    cards,invalid=decode_measurements(values,choices,rows)
    assert cards and not invalid
    bind_inventory(choices.index,cards)
    return list(approved_rows(choices).values())

def row_for(unit,idx,key):
    if unit.get("source_usage_reference"):
        v={"claims":[{"id":unit["id"],"kind":"nonclaim","supported":True,"issue":"","anchors":[]}]}
    else:
        p=idx.by_source[key][0]
        v={"claims":[{"id":unit["id"],"kind":"fact","supported":True,"issue":"","anchors":[
            {"source_key":key,"assertion":unit["text"],"passage":p.text,"passage_id":p.id,"start":p.start,"end":p.end}]}]}
    a=validate_claim_batch([unit],list(idx.documents.values()),v)[0]
    a["verdict"]="not_applicable" if unit.get("source_usage_reference") else "supported"
    return a

def scope_fixture():
    docs=copy.deepcopy(f.DOCS);idx=PassageIndex(docs);report=f.report_for()
    report["sections"][0]["source_keys"]=["source_1","source_2"]
    report["sections"][1]["body"]=[f"관찰 결과 항목 {i}은 연구의 특성을 설명한다." for i in range(5)]
    report["quotation"].update(source_language="ko",korean_translation=None)
    refresh_source_usage_notes(report)
    units=collect_units(report);audit=[]
    for u in units:
        if u["group"].startswith("section.01."):
            key=f"source_{int(u['group'].split('.')[-1])+2}"
        else:key=u["source_keys"][0]
        audit.append(row_for(u,idx,key))
    report["_claim_audit"]=audit;report["claim_citations"]=citation_groups(units,audit)
    for key,d in idx.documents.items():
        fields=[s["id"] for s in report["sections"] if key in s["source_keys"]]
        if key=="source_1":fields.append("quotation")
        p=idx.by_source[key][0]
        d["review_anchors"]=[{"field":field,"passage_id":p.id,"passage_sha256":p.sha256,"start":p.start,"end":p.end} for field in fields]
    packet,_=idx.packet()
    approve_fixture_measurements(PassageChoices(idx,packet),"movement","이동량")
    return report,docs

class FinalQualityTests(unittest.TestCase):
    def test_english_repairs_detected_without_blocking_korean_terms(self):
        report=f.report_for()
        report["sections"]=[{"id":sid,"title":"설명","body":[KO]*i+[EN],"source_keys":["source_1"]}
                            for sid,i in (("03",0),("03-4",1),("04",4))]
        report["sections"][1]["body"].append(EN)
        issues=editorial_issues(report)
        self.assertEqual({"section.03.0","section.03-4.1","section.03-4.2","section.04.4"},
                         {x["field"] for x in issues if x["code"]=="report_language_mismatch"})
        self.assertFalse(english_prose("Whychus Creek의 Stage 0 복원은 하천과 범람원의 연결을 회복한다."))
        self.assertFalse(english_prose("Kruskal–Wallis 검정과 Jaccard 지수로 식생의 변화를 비교한다."))
        with self.assertRaises(UnsupportedEvidenceError) as e:require_editorial_quality(report)
        self.assertEqual("report_language_mismatch",e.exception.code)

    def test_repair_row_english_rejected_and_valid_korean_retained(self):
        docs=copy.deepcopy(f.DOCS);idx=PassageIndex(docs);packet,_=idx.packet(keys={"source_1"});choices=PassageChoices(idx,packet)
        slot={"value":KO,"source_keys":["source_1"],"path":("sections",0,"body",0),"context":""}
        prop=repair_wire_property(slot,choices)
        from report_pipeline.passage_index import ReviewResponseError
        with self.assertRaisesRegex(ReviewResponseError,"report_language_mismatch"):
            decode_repair_row("section.03.0",slot,{"text":EN,"passage_ids":[]},prop,choices)
        fixed,refs,_=decode_repair_row("section.03.0",slot,{"text":KO,"passage_ids":[]},prop,choices)
        self.assertEqual(KO,fixed)

    def test_alias_columns_removed_before_audit_not_scientific_symbol(self):
        report=f.report_for();report["tables"]=[{"id":"table_2","title":"<표2> 사례","headers":["특징","설명","근거"],
            "rows":[["연결성","관찰","p1, p3"],["면적","관찰","p6, p7"],["어류","관찰","p17"],["기능","관찰","p22"]]},
            {"id":"table_1","title":"<표1> 단백질","headers":["단백질","설명"],"rows":[["p53","세포 관련 설명"]]}]
        self.assertEqual(4,len([i for i in editorial_issues(report) if i["code"]=="visible_internal_evidence_id"]))
        changes=strip_redundant_alias_columns(report)
        self.assertEqual([{"table":"table_2","columns":1,"alias_cells":4}],changes)
        self.assertEqual(["특징","설명"],report["tables"][0]["headers"])
        self.assertEqual("p53",report["tables"][1]["rows"][0][0])
        require_editorial_quality(report)

    def test_title_fallback_catches_mixed_name_without_model_alias(self):
        docs=q.source_docs();idx=PassageIndex(docs);cards=revalidate_cards(idx,{})
        self.assertEqual("title_fallback",cards["source_5"]["name_method"])
        self.assertIn("kissimmee 강",cards["source_5"]["name_aliases"])
        bind_subject_identities(idx,cards)
        report={"sections":[{"id":"05","source_keys":["source_4"],"body":["Kissimmee 강 및 Prime Hook 사업은 복원 사례이다."]}]}
        self.assertEqual([{"field":"section.05.0","candidate":"source_5"}],reconcile_named_source_candidates(report,idx,cards))
        unit={"id":"section.05.0.0","group":"section.05.0","text":"Kissimmee 강 복원 공사는 완료됐다.",
              "source_keys":["source_4","source_5"],"context":""}
        with self.assertRaises(UnsupportedEvidenceError) as err:row_for(unit,idx,"source_4")
        self.assertEqual("claim_named_source_mismatch",err.exception.code)
        self.assertEqual("supported",row_for(unit,idx,"source_5")["verdict"])

    def test_high_risk_metric_check_required_even_with_valid_number(self):
        docs=q.source_docs();idx=PassageIndex(docs);packet,_=idx.packet(keys={"source_1"});choices=PassageChoices(idx,packet)
        p=next(a for a,(k,pid) in choices.lookup.items() if "2.5-fold" in idx.by_id[pid].text)
        rows=approve_fixture_measurements(choices,"active riverbank area","활성 하천변 구역 면적")
        u={"id":"section.04.1.0","group":"section.04.1","text":"활성 조림 면적이 2.5배로 확대됐다.","source_keys":["source_1"],"context":""}
        prior={u["id"]:{"kind":"fact","anchors":[]}}
        assert "metric_and_value" in required_checks(u)
        sch=quality_schema(choices,[u])
        checks=sch["properties"]["units"]["properties"][u["id"]]["anyOf"][0]["properties"]["checks"]["properties"]
        self.assertEqual(["match"],checks["metric_and_value"]["enum"])
        invalid=fake_quality_row(u,p,choices.resolve(p).text,rows);invalid["checks"]["metric_and_value"]="not_applicable"
        good,bad,errors=decode_quality({"units":{u["id"]:invalid}},choices,[u],docs,prior)
        self.assertEqual("quality_required_check",errors[u["id"]]);self.assertFalse(good)
        # Independent semantic model may reject a correct number for the wrong object.
        good,bad,errors=decode_quality({"units":{u["id"]:{"decision":"revise","reason":"metric_meaning_mismatch","detail":"하천변 구역과 조림 면적은 다른 지표"}}},choices,[u],docs,prior)
        self.assertEqual("metric_meaning_mismatch",bad[u["id"]]["code"])
        self.assertFalse(good)
        correct={**u,"text":"활성 하천변 구역 면적은 2.5배로 확대됐다."}
        good,bad,errors=decode_quality({"units":{u["id"]:fake_quality_row(correct,p,choices.resolve(p).text,rows)}},choices,[correct],docs,prior)
        self.assertEqual({},errors);self.assertEqual({},bad);self.assertEqual("supported",good[u["id"]]["audit"]["verdict"])

    def test_final_scope_remove_only_unused_section_source_and_rehash_notes(self):
        report,docs=scope_fixture()
        self.assertEqual(["source_1","source_2"],report["sections"][0]["source_keys"])
        self.assertTrue(reconcile_audited_source_scope(report,docs))
        self.assertEqual(["source_1"],report["sections"][0]["source_keys"])
        self.assertNotIn("04절",report["sources"][1]["used_for"])
        self.assertIn("01절",report["sources"][1]["used_for"])

    def test_end_to_end_final_audit_exact_required_proof_and_stale_block(self):
        report,docs=scope_fixture();client=Mock()
        def reply(**kw):
            payload=json.loads(kw["input"][1]["content"]);rows={}
            for u in payload["units"]:
                refs=[a for a in u["prior_reference_ids"] if a]
                self.assertTrue(refs)
                original=next(text for doc in payload["originals"].values() for a,text in doc["passages"] if a==refs[0])
                rows[u["id"]]=fake_quality_row(u,refs[0],original,payload.get("source_measurements",[]))
            return model_response({"units":rows})
        client.responses.create.side_effect=reply
        with patch.object(gen,"get_openai_client",return_value=client):
            gen.review_final_quality(report,docs,quality_cache={})
        self.assertGreater(client.responses.create.call_count,0)
        self.assertTrue(verify_quality_manifest(report,report["_claim_audit"],report["_quality_audit"]))
        self.assertEqual(["source_1"],report["sections"][0]["source_keys"])
        bad=copy.deepcopy(report["_quality_audit"]);bad["records"][0]["checks"]["scope"]="not_applicable"
        with self.assertRaises(EvidenceError):verify_quality_manifest(report,report["_claim_audit"],bad)
        with self.assertRaises(EvidenceError):verify_quality_manifest(report,report["_claim_audit"],None)

if __name__=="__main__":unittest.main()
