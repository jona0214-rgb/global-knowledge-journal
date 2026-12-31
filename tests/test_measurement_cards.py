"""Regression: deterministic source-occurrence integrity and mock semantics.
The live model must be tested separately; these fixtures are synthetic."""
import copy,json,sys,unittest
from pathlib import Path
from unittest.mock import Mock,patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
from report_pipeline.measurement_cards import (candidates,decode_measurements,bind_inventory,approved_rows,
    report_occurrences,measurement_schema,revalidate_measurements)
from report_pipeline.quantity_match import quantity_occurrences,supported_quantities
from report_pipeline.passage_index import PassageIndex,PassageChoices
from report_pipeline.final_quality import quality_schema,decode_quality,verify_quality_manifest
from report_pipeline.source_evidence import EvidenceError
from test_final_quality import fake_quality_row,scope_fixture,model_response
import generate_report as gen

def make(text):
    docs=[{"title":"Synthetic measurement study","publisher":"Fixture","url":"https://example.org/source","document_text":text}]
    idx=PassageIndex(docs);packet,_=idx.packet()
    return docs,idx,PassageChoices(idx,packet)

def alias_for(c,phrase,prefer_metric=False):
    if not phrase:return None
    def content(v):return v if isinstance(v,str) else v["text"]
    aliases=[k for k,v in c["clause_choices"].items() if phrase.casefold() in content(v).casefold()]
    if prefer_metric:
        aliases.sort(key=lambda k:k not in c["metric_clause_ids"])
    return aliases[0] if aliases else "unknown_fixture_clause"

def proposal(c,metric,ko,**kw):
    qualifiers={k+"_clause_id":alias_for(c,kw.pop(k+"_original",None)) for k in ("context","time","comparator")}
    return {"occurrence_id":c["occurrence_id"],"metric_clause_id":alias_for(c,metric,True),"metric_ko":ko,
            **qualifiers,"result_status":"observed",**kw}


def unit(text,group="table.table_1.0"):
    return {"id":group+".0","group":group,"text":text,"context":"실제 관측 지표와 변화","source_keys":["source_1"]}

def fold(rows,value="2.5"):
    return [c for c in rows.values() if c["quantity_type"]=="fold" and c["value"]==value]

class MeasurementCardsTests(unittest.TestCase):
    def test_exact_raw_offsets_after_nfkc_and_repeated_numbers(self):
        text="２.５배, 1,500㎡; 2.5-fold, 2.5-fold"
        rows=quantity_occurrences(text)
        self.assertEqual(["２.５배","1,500㎡","2.5-fold","2.5-fold"],[text[r["start"]:r["end"]] for r in rows])
        self.assertEqual(["2.5","1500","2.5","2.5"],[r["value"] for r in rows])
        self.assertEqual(4,len(rows))

    def test_same_number_nearby_distinct_metrics(self):
        docs,idx,ch=make("Two years after restoration, the riparian area expanded 2.5-fold, and species richness increased significantly. Water storage improved.")
        rows=candidates(ch);c=fold(rows)[0]
        self.assertIn("riparian area",c["clause"]);self.assertNotIn("species richness",c["clause"])
        for wrong in ("species richness","Water storage"):
            good,bad=decode_measurements([proposal(c,wrong,"식생 다양성")],ch,rows)
            self.assertFalse(good);self.assertIn(c["occurrence_id"],bad)
        good,bad=decode_measurements([proposal(c,"riparian area","하천변 면적",time_original="Two years after restoration")],ch,rows)
        self.assertFalse(bad);self.assertEqual(1,len(good))
        bind_inventory(idx,good);valid=list(approved_rows(ch).values());u=unit("하천변 면적 | 2.5배 증가")
        raw=fake_quality_row(u,valid[0]["passage_alias"],measurement_rows=valid)
        passed,bad,invalid=decode_quality({"units":{u["id"]:raw}},ch,[u],docs,{u["id"]:{"kind":"fact"}})
        self.assertFalse(bad or invalid);self.assertEqual(c["start"],passed[u["id"]]["quantity_proofs"][0]["start"])

    def test_coordinated_metrics_keep_distinct_occurrence_ids(self):
        _,idx,ch=make("The sensor sensitivity increased 2.5-fold and the baseline noise decreased 2.5-fold under matched test conditions.")
        rows=candidates(ch);cs=fold(rows)
        self.assertEqual(2,len(cs));self.assertNotEqual(cs[0]["occurrence_id"],cs[1]["occurrence_id"])
        self.assertNotIn("baseline noise",cs[0]["clause"]);self.assertNotIn("sensor sensitivity",cs[1]["clause"])
        good,bad=decode_measurements([proposal(cs[0],"sensor sensitivity","센서 감도"),proposal(cs[1],"baseline noise","기준 잡음")],ch,rows)
        self.assertFalse(bad);bind_inventory(idx,good)
        u=unit("센서 감도 2.5배, 기준 잡음 2.5배")
        self.assertEqual(["q1","q2"],list(report_occurrences(u)))
        options=quality_schema(ch,[u])["properties"]["units"]["properties"][u["id"]]["anyOf"][0]["properties"]["quantity_bindings"]["properties"]
        self.assertEqual(set(good),set(options["q1"]["enum"]));self.assertEqual(set(good),set(options["q2"]["enum"]))

    def test_adjacent_other_discipline_numeric_metric_rejected(self):
        cases=[
            ("The assay found a 12% increase in carrier mobility, while sheet resistance fell significantly.","percent","12","carrier mobility","sheet resistance","이동도"),
            ("연구팀은 평균 응답 시간이 15% 감소했으며 이용자 만족도도 개선되었다. 조사 결과를 두 지표로 구분했다.","percent","15","평균 응답 시간","이용자 만족도","응답 시간"),
            ("The observed storage volume rose to 1,500 cubic meters; the projected peak demand would increase.","m3","1500","storage volume","peak demand","저장 부피"),
            ("The survey included 800 people, and median household income rose significantly.","people","800","survey","household income","설문 참여 인원"),
        ]
        for text,kind,value,metric,wrong,ko in cases:
            with self.subTest(kind=kind):
                _,idx,ch=make(text);rows=candidates(ch)
                c=next(c for c in rows.values() if (c["quantity_type"],c["value"])==(kind,value))
                self.assertFalse(decode_measurements([proposal(c,wrong,ko)],ch,rows)[0])
                self.assertTrue(decode_measurements([proposal(c,metric,ko)],ch,rows)[0])

    def test_temporal_prefix_requires_specific_time_and_event(self):
        _,idx,ch=make("In July 2021, the restoration construction was completed. The monitoring program continued afterwards.")
        rows=candidates(ch);c=next(c for c in rows.values() if c["value"]=="2021")
        self.assertFalse(decode_measurements([proposal(c,"monitoring program","모니터링")],ch,rows)[0])
        self.assertNotIn(c["numeric_clause_id"],c["metric_clause_ids"])
        self.assertFalse(decode_measurements([proposal(c,"July 2021","일자")],ch,rows)[0])
        accepted,errors=decode_measurements([proposal(c,"restoration construction","복원 공사",result_status="date_or_duration")],ch,rows)
        self.assertTrue(accepted);self.assertFalse(errors)
        self.assertIn("2021",accepted[c["occurrence_id"]]["time_original"])
        self.assertTrue(decode_measurements([proposal(c,"restoration construction","복원 공사",time_original="July 2021",result_status="date_or_duration")],ch,rows)[0])

    def test_bare_source_year_independent_of_same_number_with_units(self):
        self.assertIn(("calendar_year","2021"),supported_quantities("In 2021, 2021 people participated."))
        self.assertIn(("people","2021"),supported_quantities("In 2021, 2021 people participated."))

    def test_reject_missing_inventory_invalid_id_and_wrong_source_ownership(self):
        docs,idx,ch=make("The active riparian area increased 2.5-fold relative to its baseline after restoration.")
        u=unit("하천변 면적 | 2.5배 증가");p=next(iter(ch.lookup));rows=candidates(ch);c=fold(rows)[0]
        schema=quality_schema(ch,[u])["properties"]["units"]["properties"][u["id"]]
        self.assertNotIn("anyOf",schema) # revise-only if measured object is not pre-established
        good,bad=decode_measurements([proposal({**c,"occurrence_id":"fabricated"},"riparian area","하천변 면적")],ch,rows)
        self.assertFalse(good);self.assertTrue(bad)
        good,bad=decode_measurements([proposal(c,"riparian area","하천변 면적")],ch,rows);bind_inventory(idx,good)
        valid=list(approved_rows(ch).values());row=fake_quality_row(u,valid[0]["passage_alias"],measurement_rows=valid)
        row["quantity_bindings"]["q1"]="source_2.10.20.fake"
        a,b,invalid=decode_quality({"units":{u["id"]:row}},ch,[u],docs,{u["id"]:{"kind":"fact"}})
        self.assertFalse(a or b);self.assertEqual("quality_unknown_quantity_occurrence",invalid[u["id"]])
        wrong=copy.deepcopy(good);wrong[c["occurrence_id"]]["metric_start"]+=1
        self.assertFalse(revalidate_measurements(idx,wrong))

    def test_model_cannot_select_an_unapproved_neighbor_metric_id(self):
        docs,idx,ch=make("The measured area increased 2.5-fold, but diversity increased significantly in the same habitat.")
        rows=candidates(ch);c=fold(rows)[0];good,_=decode_measurements([proposal(c,"measured area","측정 면적")],ch,rows);bind_inventory(idx,good)
        u=unit("식생 다양성 | 2.5배 증가")
        # Model semantic rejection still required; code cannot prove a
        # free-form Korean paraphrase is false solely from numeric equality.
        passed,bad,invalid=decode_quality({"units":{u["id"]:{"decision":"revise","reason":"metric_meaning_mismatch","detail":"다른 측정 대상"}}},ch,[u],docs,{u["id"]:{"kind":"fact"}})
        self.assertFalse(passed or invalid);self.assertEqual("metric_meaning_mismatch",bad[u["id"]]["code"])

    def test_measurement_inventory_is_planned_in_same_api_request(self):
        from test_quality_first_p0 import source_docs,form
        from test_passage_index import plan_for
        docs=source_docs();client=Mock();idx=PassageIndex(docs);plan=plan_for(idx)
        def reply(**kw):
            p=json.loads(kw["input"][1]["content"])
            self.assertNotIn("units",p);self.assertNotIn("report",p)
            self.assertIn("source_measurements",kw["text"]["format"]["schema"]["required"])
            aliases={k:d["passages"][0][0] for k,d in p["documents"].items()}
            fields={field:{"focus":row["focus"],"passage_ids":[aliases[a["source_key"]] for a in row["anchors"]]} for field,row in plan["fields"].items()}
            cards={k:form(subject_scope=a) for k,a in aliases.items()}
            c=next(c for c in p["measurement_candidates"] if c["quantity_type"]=="fold" and "active riverbank area" in c["clause"])
            return model_response({"fields":fields,"source_fact_cards":cards,
                                   "source_measurements":[proposal(c,"active riverbank area","활성 하천변 면적")]})
        client.responses.create.side_effect=reply
        p=gen.create_report_evidence_plan(client,"wetland",docs)
        evidence,p=gen.ensure_source_usage_plan(client,"wetland",docs,p)
        self.assertEqual(1,client.responses.create.call_count)
        self.assertEqual(1,len(p["source_measurements"]))
        self.assertEqual(1,len(evidence[0]["draft_measurements"]))

    def test_supplemental_source_only_call_has_no_draft_or_review_text(self):
        report,docs=scope_fixture()
        for d in docs:d.pop("draft_measurements",None)
        client=Mock();calls=[]
        def reply(**kw):
            data=json.loads(kw["input"][1]["content"]);calls.append(kw["text"]["format"]["name"])
            if "measurement_candidates" in data:
                self.assertEqual({"originals","measurement_candidates"},set(data))
                self.assertNotIn("이동량은 12% 늘었다",json.dumps(data,ensure_ascii=False))
                return model_response({"source_measurements":[proposal(c,"movement","이동량") for c in data["measurement_candidates"] if "movement" in c["clause"]]})
            return model_response({"units":{u["id"]:fake_quality_row(u,u["prior_reference_ids"][0],measurement_rows=data["source_measurements"]) for u in data["units"]}})
        client.responses.create.side_effect=reply
        with patch.object(gen,"get_openai_client",return_value=client):gen.review_final_quality(report,docs)
        self.assertEqual(1,calls.count("source_only_measurements"))
        self.assertTrue(verify_quality_manifest(report,report["_claim_audit"],report["_quality_audit"]))

    def test_model_schema_never_requires_original_text_copy(self):
        _,idx,ch=make("Two years after restoration, area expanded 2.5-fold, and diversity increased significantly in the habitat.")
        rows=candidates(ch);schema=measurement_schema(rows)["items"]["properties"]
        self.assertEqual({"occurrence_id","metric_clause_id","metric_ko","context_clause_id","time_clause_id","comparator_clause_id","result_status"},set(schema))
        self.assertNotIn("metric_original",schema)
        self.assertLessEqual(len(schema["metric_clause_id"]["enum"]),12)
        from report_pipeline.measurement_cards import wire_rows
        wire=wire_rows(rows)
        self.assertTrue(all(c["numeric_clause_id"]=="c0" for c in wire))

    def test_missing_optional_fields_do_not_block_real_numeric_clause(self):
        _,idx,ch=make("The observed storage volume rose to 1,500 cubic meters in the measurement period.")
        rows=candidates(ch);c=next(c for c in rows.values() if c["value"]=="1500")
        good,bad=decode_measurements([proposal(c,"storage volume",None,result_status="unclear")],ch,rows)
        self.assertFalse(bad);self.assertEqual(1,len(good))
        card=next(iter(good.values()));self.assertEqual("",card["metric_ko"]);self.assertIsNone(card["time_original"]);self.assertIsNone(card["comparator_original"])
        self.assertEqual(c["clause"],card["metric_original"]);bind_inventory(idx,good);self.assertEqual(1,len(approved_rows(ch)))

    def test_invalid_qualifier_is_discarded_and_logged_per_field(self):
        _,idx,ch=make("The measured response increased by 2.5-fold, while quality improved in the same period.")
        rows=candidates(ch);c=fold(rows)[0];row=proposal(c,"measured response","응답",time_clause_id="fabricated-time",comparator_clause_id="bad-comparator")
        good,issues=decode_measurements([row],ch,rows)
        self.assertIn(c["occurrence_id"],good);self.assertEqual({"time_clause_id":"unknown_qualifier_clause","comparator_clause_id":"unknown_qualifier_clause"},issues[c["occurrence_id"]])
        card=good[c["occurrence_id"]];self.assertIsNone(card["time_original"]);self.assertIsNone(card["comparator_original"])
        from report_pipeline.measurement_cards import measurement_diagnostics
        d=measurement_diagnostics(good,issues,rows)
        self.assertEqual(0,d["blocked"]);self.assertEqual(1,d["approved_with_warnings"])
        self.assertEqual(1,d["field_reasons"]["time_clause_id:unknown_qualifier_clause"])
        self.assertEqual(good,revalidate_measurements(idx,good))

    def test_metric_clause_id_cannot_migrate_to_adjacent_metric(self):
        _,idx,ch=make("The active riparian area expanded 2.5-fold, and species richness increased significantly.")
        rows=candidates(ch);c=fold(rows)[0]
        wrong=proposal(c,"species richness","종 풍부도")
        self.assertIn(wrong["metric_clause_id"],c["clause_choices"])
        good,issues=decode_measurements([wrong],ch,rows)
        self.assertFalse(good);self.assertEqual("wrong_metric_scope",issues[c["occurrence_id"]]["metric_clause_id"])
        valid=proposal(c,"active riparian area","하천변 면적")
        self.assertTrue(decode_measurements([valid],ch,rows)[0])

    def test_duplicate_occurrence_blocks_all_copies_and_has_specific_reason(self):
        _,idx,ch=make("The response amplitude increased 2.5-fold under matched measurement conditions.")
        rows=candidates(ch);c=fold(rows)[0];r=proposal(c,"response amplitude","응답 진폭")
        good,issues=decode_measurements([r,r,r],ch,rows)
        self.assertFalse(good);self.assertEqual("duplicate_occurrence",issues[c["occurrence_id"]]["occurrence_id"])

    def test_unknown_status_label_are_not_semantic_approval(self):
        docs,idx,ch=make("The target is a 2.5-fold increase in measured area, not an observed result.")
        rows=candidates(ch);c=fold(rows)[0];r=proposal(c,"target","",result_status="unclear")
        good,issues=decode_measurements([r],ch,rows);self.assertTrue(good);self.assertIn("metric_ko",issues[c["occurrence_id"]])
        bind_inventory(idx,good)
        u=unit("면적 | 실측 결과 2.5배 증가")
        result={"units":{u["id"]:{"decision":"revise","reason":"status_mismatch","detail":"목표와 관측을 혼동함"}}}
        passed,bad,invalid=decode_quality(result,ch,[u],docs,{u["id"]:{"kind":"fact"}})
        self.assertFalse(passed or invalid);self.assertEqual("status_mismatch",bad[u["id"]]["code"])

    def test_manifest_rejects_stale_occurrence_and_missing_qualifier_proof(self):
        report,docs=scope_fixture();client=Mock()
        def reply(**kw):
            data=json.loads(kw["input"][1]["content"]);return model_response({"units":{u["id"]:fake_quality_row(u,u["prior_reference_ids"][0],measurement_rows=data["source_measurements"]) for u in data["units"]}})
        client.responses.create.side_effect=reply
        with patch.object(gen,"get_openai_client",return_value=client):gen.review_final_quality(report,docs)
        m=report["_quality_audit"];self.assertTrue(verify_quality_manifest(report,report["_claim_audit"],m))
        for field in ("clause_end","occurrence_id","report_start","qualifier_proofs","metric_clause_id","numeric_clause_id"):
            b=copy.deepcopy(m);q=next(x["quantity_proofs"][0] for x in b["records"] if x["quantity_proofs"])
            q[field]=999999 if field not in {"occurrence_id","metric_clause_id","numeric_clause_id"} else "madeup"
            with self.assertRaises(EvidenceError):verify_quality_manifest(report,report["_claim_audit"],b)

if __name__=="__main__":unittest.main()
