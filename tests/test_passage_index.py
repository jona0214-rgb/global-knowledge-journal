import copy
import json
import os
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import generate_report as gen
import run_daily_report as runner
from report_pipeline.claim_evidence import collect_units, validate_claim_batch
from report_pipeline.passage_index import (
    PassageIndex, PLAN_FIELDS, ReviewResponseError, UnsupportedEvidenceError,
    resolve_whole_verdict, resolve_claim_verdict, validate_plan, writer_packet,
    PassageChoices, plan_schema, decode_plan_fields,
    claim_choice_schema, decode_claim_choices, plan_sources,
)
from report_pipeline.review_contract import whole_choice_schema, decode_whole_choices
from report_pipeline.source_documents import GAP, validate_review_anchors
from report_pipeline.publication_gate import verify_index_anchor, verify_indexed_source_coverage
from report_pipeline.source_evidence import EvidenceError


ORIGINAL = "In the field study researchers observed a 12% increase in movement, but causation was not established."
DOCS = [{"url": f"https://example.org/{i}", "title": f"Original {i}", "publisher": "Publisher",
         "kind": "primary_research" if i == 1 else "editorial_report",
         "case_evidence": {"role":"firsthand","name":"Movement field study","origin":"Publisher"} if i==1 else {"role":"context","name":"","origin":""},
         "document_text": f"Original {i}. {ORIGINAL}", "document_metadata": {},
         "scope": "not proof", "summary": "do not send"} for i in range(1, 7)]


def plan_for(index):
    return {"fields": {field: {"focus": "Explain context, result and limitation.",
            "anchors": [{"source_key": (key := f"source_{1 if field in ('04', 'quotation') else i % 6 + 1}"),
                         "passage_id": index.by_source[key][0].id}]}
            for i, field in enumerate(PLAN_FIELDS)}}


def report_for():
    return {"title": "Movement field study", "category": {},
            "sections": [{"id": "04", "source_keys": ["source_1"], "body": ["이동량은 12% 늘었다."]},
                         {"id": "01", "source_keys": [f"source_{i}" for i in range(2, 7)], "body": ["관찰 연구다."]}],
            "quotation": {"kind": "paraphrase", "source_url": DOCS[0]["url"],
                          "source_title": DOCS[0]["title"], "quote": "Movement increased by 12%."},
            "sources": [{k: d[k] for k in ("url", "title", "publisher")} for d in DOCS]}


def whole_for(index, report):
    return {"passed": True, "issues": [], "anchors": [
        {"field": field, "source_key": key, "passage_id": index.by_source[key][0].id}
        for field, keys in [(s["id"], s["source_keys"]) for s in report["sections"]]
        + [("quotation", ["source_1"])] for key in keys]}


def claims_for(index, units):
    return {"claims": [{"id": u["id"], "kind": "fact", "supported": True, "issue": "",
                       "anchors": [{"source_key": (key := u["source_keys"][0]), "assertion": u["text"],
                                    "passage_id": index.by_source[key][0].id}]} for u in units]}


def aliases_for(index,keys=None,compact=False):
    packet,_=index.packet(keys=keys,topic="Movement",compact=compact)
    choices=PassageChoices(index,packet)
    return choices,{pid:alias for alias,(_,pid) in choices.lookup.items()}

def model_plan_for(index,fields=PLAN_FIELDS):
    _,aliases=aliases_for(index,compact=True)
    raw=plan_for(index)["fields"]
    return {"fields":{f:{"focus":raw[f]["focus"],"passage_ids":[aliases[x["passage_id"]] for x in raw[f]["anchors"]]} for f in fields}}

def model_whole_for(index,report):
    _,aliases=aliases_for(index)
    raw=whole_for(index,report)
    anchors={}
    for x in raw["anchors"]:
        anchors.setdefault(x["field"],{}).setdefault(x["source_key"],[]).append(aliases[x["passage_id"]])
    return {**raw,"anchors":anchors}

def model_claims_for(index,units):
    _,aliases=aliases_for(index,{key for u in units for key in u["source_keys"]})
    raw=claims_for(index,units)["claims"]
    return {"claims":{row["id"]:{"kind":row["kind"],"supported":row["supported"],"issue":row["issue"],
                    "passage_ids":[aliases[x["passage_id"]] for x in row["anchors"]]} for row in raw}}


def model_claims_v2_for(index,units,*,expanded=True):
    from report_pipeline.claim_review_contract import claim_packet,structural_candidate
    choices=PassageChoices(index,claim_packet(index,units,expanded=expanded))
    aliases={pid:alias for alias,(_,pid) in choices.lookup.items()}
    result={}
    for u in units:
        if structural_candidate(u):
            result[u["id"]]={"kind":"nonclaim","status":"not_applicable","reason_code":"structural_label","detail":"pure label","passage_ids":[]}
        else:
            key=u["source_keys"][0]
            pid=next(pid for pid,_ in claim_packet(index,units,expanded=expanded)[key]["passages"])
            result[u["id"]]={"kind":"fact","status":"supported","reason_code":"none","detail":"","passage_ids":[aliases[pid]]}
    return {"claims":result}


class PassageIndexTests(unittest.TestCase):
    def test_stable_exact_offsets_and_gap(self):
        docs = copy.deepcopy(DOCS)
        docs[0]["document_text"] = ("Separate observation. " * 80) + GAP + (ORIGINAL + " ") * 20
        index = PassageIndex(docs)
        self.assertEqual(list(index.by_id), list(PassageIndex(docs).by_id))
        for p in index.by_source["source_1"]:
            self.assertEqual(docs[0]["document_text"][p.start:p.end], p.text)
            self.assertNotIn(GAP.strip(), p.text)
            self.assertTrue(45 <= len(p.text) <= 240)
        part = index.by_source["source_1"][0]
        with self.assertRaisesRegex(ReviewResponseError, "passage_source_mismatch"):
            index.resolve("source_2", part.id)
        with self.assertRaisesRegex(ReviewResponseError, "unknown_passage_id"):
            index.resolve("source_1", "invented")
        with self.assertRaisesRegex(ReviewResponseError, "passage_not_in_review_input"):
            index.resolve("source_1", part.id, allowed_ids=set())
        docs[0]["document_text"] = "X" + docs[0]["document_text"]
        with self.assertRaisesRegex(EvidenceError, "무결성"):
            index.resolve("source_1", part.id)

    def test_plan_80_percent_mandatory_case_and_shown_ids(self):
        index = PassageIndex(DOCS)
        _, shown = index.packet()
        plan = plan_for(index)
        validate_plan(plan, index, shown)
        bad = copy.deepcopy(plan)
        bad["fields"].pop("03-4")
        bad["fields"].pop("03-5")
        self.assertEqual(10,len(validate_plan(bad,index,shown)["fields"]))
        bad["fields"].pop("01")
        with self.assertRaisesRegex(ReviewResponseError,"plan_field_coverage"):
            validate_plan(bad,index,shown)
        for required in ("04","quotation"):
            bad=copy.deepcopy(plan)
            bad["fields"].pop(required)
            with self.assertRaisesRegex(ReviewResponseError,"plan_required_field_missing"):
                validate_plan(bad,index,shown)
        bad = copy.deepcopy(plan)
        bad["fields"]["04"]["anchors"] = bad["fields"]["01"]["anchors"]
        # Force a nondirect original, still a real ID.
        bad["fields"]["04"]["anchors"] = [{"source_key": "source_2", "passage_id": index.by_source["source_2"][0].id}]
        with self.assertRaisesRegex(ReviewResponseError, "plan_no_direct_case"):
            validate_plan(bad, index, shown)
        diminished = shown - {plan["fields"]["01"]["anchors"][0]["passage_id"]}
        with self.assertRaisesRegex(ReviewResponseError, "passage_not_in_review_input"):
            validate_plan(plan, index, diminished)

    def test_planning_coverage_can_be_four_but_case_and_original_ids_remain_required(self):
        index=PassageIndex(DOCS)
        _,shown=index.packet()
        plan=plan_for(index)
        for item in plan["fields"].values():
            for link in item["anchors"]:
                if link["source_key"] in {"source_5","source_6"}:
                    link.update(source_key="source_4",passage_id=index.by_source["source_4"][0].id)
        self.assertEqual(4,len(plan_sources(plan["fields"])))
        self.assertEqual(plan,validate_plan(plan,index,shown))
        for item in plan["fields"].values():
            for link in item["anchors"]:
                if link["source_key"]=="source_4":
                    link.update(source_key="source_3",passage_id=index.by_source["source_3"][0].id)
        with self.assertRaisesRegex(ReviewResponseError,"plan_source_coverage"):
            validate_plan(plan,index,shown)

    def test_plan_only_failed_field_replanned_and_duplicate_alias_deduplicated(self):
        index=PassageIndex(DOCS)
        initial=model_plan_for(index)
        initial["fields"]["04"]["passage_ids"]=["unknown"]
        initial["fields"]["01"]["passage_ids"]*=2
        repaired=model_plan_for(index,["04"])
        client=Mock()
        client.responses.create.return_value=SimpleNamespace(id="mock",status="completed",usage=None,output=[])
        with patch.object(gen,"parse_completed_json",side_effect=[initial,repaired]):
            final=gen.create_report_evidence_plan(client,"Movement",DOCS)
        self.assertEqual(plan_for(index),final)
        self.assertEqual(2,client.responses.create.call_count)
        second=client.responses.create.call_args_list[1].kwargs
        self.assertEqual(["04"],json.loads(second["input"][1]["content"])["requested_fields"])
        self.assertEqual(["04"],second["text"]["format"]["schema"]["properties"]["fields"]["required"])

    def test_optional_outline_gap_passes_without_paid_repair(self):
        index=PassageIndex(DOCS)
        for omitted in [("01",),("01","02")]:
            with self.subTest(omitted=omitted):
                client=Mock()
                client.responses.create.return_value=SimpleNamespace(id="mock",status="completed",usage=None,output=[])
                initial=model_plan_for(index)
                for field in omitted:initial["fields"][field]["passage_ids"]=[]
                with patch.object(gen,"parse_completed_json",return_value=initial):
                    plan=gen.create_report_evidence_plan(client,"Movement",DOCS)
                self.assertEqual(12-len(omitted),len(plan["fields"]))
                self.assertNotIn(omitted[0],plan["fields"])
                self.assertEqual(1,client.responses.create.call_count)
        # The mandatory case cannot be waived even with 11 good fields.
        client=Mock()
        client.responses.create.return_value=SimpleNamespace(id="mock",status="completed",usage=None,output=[])
        initial=model_plan_for(index)
        initial["fields"]["04"]["passage_ids"]=[]
        with patch.object(gen,"parse_completed_json",return_value=initial):
            with self.assertRaisesRegex(EvidenceError,"확인 불가"):
                gen.create_report_evidence_plan(client,"Movement",DOCS)
        self.assertEqual(2,client.responses.create.call_count)

    def test_model_review_decoding_uses_real_source_and_unit_text(self):
        index=PassageIndex(DOCS);report=report_for()
        choices,_=aliases_for(index)
        whole=model_whole_for(index,report)
        self.assertEqual(whole_for(index,report),decode_whole_choices(whole,choices,report))
        unit=next(u for u in collect_units(report) if u["id"].startswith("section.04"))
        allowed,_=aliases_for(index,set(unit["source_keys"]))
        claim=model_claims_for(index,[unit])
        resolved=decode_claim_choices(claim,allowed,[unit])
        self.assertEqual(unit["text"],resolved["claims"][0]["anchors"][0]["assertion"])
        self.assertEqual(claims_for(index,[unit]),resolved)
        invalid=copy.deepcopy(claim)
        invalid["claims"][unit["id"]]["passage_ids"]=["invented"]
        with self.assertRaisesRegex(ReviewResponseError,"unknown_passage_id"):
            decode_claim_choices(invalid,allowed,[unit])
        bad=copy.deepcopy(claim);bad["claims"][unit["id"]].update(supported=False,issue="unsupported")
        with self.assertRaises(UnsupportedEvidenceError):
            decode_claim_choices(bad,allowed,[unit])

    def test_writer_omits_topic_database_but_preserves_original_text(self):
        with patch.object(gen, "load_text", wraps=gen.load_text) as loader:
            prompt = gen.build_user_prompt("2026-12-29", {"topic": "습지", "main_category": "자연·환경·지리"})
        self.assertNotIn(gen.TOPIC_DB_PATH, [call.args[0] for call in loader.call_args_list])
        self.assertNotIn("{{ topic_db }}", prompt)
        packet = writer_packet(DOCS)
        self.assertEqual(DOCS[0]["document_text"], packet["source_1"]["document_text"])
        self.assertNotIn("summary", packet["source_1"])
        self.assertNotIn("scope", packet["source_1"])

    def test_plan_tests_compact_then_expanded_and_no_third_call(self):
        index = PassageIndex(DOCS)
        client = Mock()
        client.responses.create.return_value = SimpleNamespace(id="mock", status="completed", usage=None, output=[])
        with patch.object(gen, "parse_completed_json", side_effect=[{"fields": {}}, model_plan_for(index)]):
            plan=gen.create_report_evidence_plan(client, "Movement", DOCS)
            self.assertEqual(10,len(plan["fields"]))
            self.assertTrue({"04","quotation"}<=set(plan["fields"]))
        self.assertEqual(2, client.responses.create.call_count)
        client.reset_mock()
        with patch.object(gen, "parse_completed_json", return_value={"fields": {}}):
            with self.assertRaisesRegex(EvidenceError, "확인 불가"):
                gen.create_report_evidence_plan(client, "Movement", DOCS)
        self.assertEqual(2, client.responses.create.call_count)

    def test_whole_and_claim_ids_resolve_to_old_exact_passage_validation(self):
        evidence = copy.deepcopy(DOCS)
        index = PassageIndex(evidence)
        report = report_for()
        _, shown = index.packet()
        verdict = whole_for(index, report)
        resolved = resolve_whole_verdict(report, index, verdict, shown)
        validate_review_anchors(report, evidence, resolved)
        self.assertEqual(index.by_source["source_1"][0].id, evidence[0]["review_anchors"][0]["passage_id"])
        unit = next(u for u in collect_units(report) if u["id"].startswith("section.04"))
        claim = claims_for(index, [unit])
        validated = validate_claim_batch([unit], evidence, resolve_claim_verdict([unit], index, claim, shown))
        self.assertEqual(index.by_source["source_1"][0].sha256, validated[0]["anchors"][0]["passage_sha256"])
        wrong = copy.deepcopy(unit)
        wrong["text"] = "이동량은 15% 늘었다."
        with self.assertRaisesRegex(UnsupportedEvidenceError, "수치"):
            validate_claim_batch([wrong], evidence, resolve_claim_verdict(
                [wrong], index, claims_for(index, [wrong]), shown))
        claim["claims"][0]["anchors"][0]["passage_id"] = index.by_source["source_2"][0].id
        with self.assertRaisesRegex(ReviewResponseError, "passage_source_mismatch"):
            resolve_claim_verdict([unit], index, claim, shown)

    def test_review_only_retry_then_exhaustive_claim_review_unchanged_draft(self):
        evidence = copy.deepcopy(DOCS)
        report = report_for()
        index = PassageIndex(evidence)
        whole = model_whole_for(index, report)
        bad = copy.deepcopy(whole)
        bad["anchors"]["04"]["source_1"] = ["wrong"]
        claim = model_claims_v2_for(index, collect_units(report))
        client = Mock()
        client.responses.create.return_value = SimpleNamespace(id="mock", status="completed", output=[], usage=None)
        with patch.object(gen, "get_openai_client", return_value=client), \
             patch.object(gen, "parse_completed_json", side_effect=[bad, whole, claim]):
            gen.review_report_evidence(report, evidence)
        calls = client.responses.create.call_args_list
        self.assertEqual(["source_evidence_review", "source_evidence_review", "claim_review"],
                         [c.kwargs["text"]["format"]["name"] for c in calls])
        self.assertEqual(json.loads(calls[0].kwargs["input"][1]["content"])["draft"],
                         json.loads(calls[1].kwargs["input"][1]["content"])["draft"])
        self.assertEqual(len(collect_units(report)), len(report["_claim_audit"]))

    def test_claim_batch_response_retry_does_not_rerun_whole_review(self):
        evidence = copy.deepcopy(DOCS)
        report = report_for()
        index = PassageIndex(evidence)
        whole = model_whole_for(index, report)
        claim = model_claims_v2_for(index, collect_units(report))
        bad = copy.deepcopy(claim)
        missing=next(iter(bad["claims"]))
        bad["claims"].pop(missing)
        retry=model_claims_v2_for(index,[u for u in collect_units(report) if u["id"]==missing])
        client = Mock()
        client.responses.create.return_value = SimpleNamespace(id="mock", status="completed", output=[], usage=None)
        with patch.object(gen, "get_openai_client", return_value=client), \
             patch.object(gen, "parse_completed_json", side_effect=[whole, bad, retry]):
            gen.review_report_evidence(report, evidence)
        self.assertEqual(["source_evidence_review", "claim_review", "claim_review"], [
            c.kwargs["text"]["format"]["name"] for c in client.responses.create.call_args_list])
        self.assertEqual(len(collect_units(report)), len(report["_claim_audit"]))

    def test_indexed_manifest_audit_cannot_drop_or_change_anchor(self):
        evidence = copy.deepcopy(DOCS)
        report = report_for()
        index = PassageIndex(evidence)
        _, shown = index.packet()
        validate_review_anchors(report, evidence, resolve_whole_verdict(report, index, whole_for(index, report), shown))
        verify_indexed_source_coverage(report, evidence)
        anchor = copy.deepcopy(evidence[0]["review_anchors"][0])
        verify_index_anchor(anchor, "source_1")
        anchor["start"] += 1
        with self.assertRaisesRegex(EvidenceError, "invalid indexed"):
            verify_index_anchor(anchor, "source_1")
        evidence[0]["review_anchors"].pop()
        with self.assertRaisesRegex(EvidenceError, "coverage mismatch"):
            verify_indexed_source_coverage(report, evidence)

    def test_exhausted_response_retry_is_bounded_and_disallows_claim_audit(self):
        evidence = copy.deepcopy(DOCS)
        report = report_for()
        bad = model_whole_for(PassageIndex(evidence), report)
        bad["anchors"]["04"]["source_1"] = ["unknown"]
        client = Mock()
        client.responses.create.return_value = SimpleNamespace(id="mock", status="completed", output=[], usage=None)
        with patch.object(gen, "get_openai_client", return_value=client), \
             patch.object(gen, "parse_completed_json", return_value=bad):
            with self.assertRaisesRegex(ReviewResponseError, "review_retry_exhausted"):
                gen.review_report_evidence(report, evidence)
        self.assertEqual(2, client.responses.create.call_count)
        self.assertNotIn("_claim_audit", report)

    def test_substantive_failure_not_retried_and_no_publication(self):
        client = Mock()
        client.responses.create.return_value = SimpleNamespace(id="mock", status="completed", output=[], usage=None)
        with patch.object(gen, "get_openai_client", return_value=client), \
             patch.object(gen, "parse_completed_json", return_value={"passed": False, "issues": ["unsupported statistic"]}):
            with self.assertRaisesRegex(UnsupportedEvidenceError, "unsupported statistic"):
                gen.review_report_evidence(report_for(), copy.deepcopy(DOCS))
        self.assertEqual(1, client.responses.create.call_count)
        report = report_for()
        report.update(title="Evidence test", category={}, _retrieved_sources=copy.deepcopy(DOCS))
        topic = {"topic": "Evidence test", "main_category": "기술·공학", "mid_category": "검증", "sub_category": "검증"}
        with patch.object(runner, "load_json", return_value={}), \
             patch.object(runner, "select_topic", return_value=topic), \
             patch.object(runner, "validate_report_structure"), \
             patch.object(runner, "normalize_table_rows", side_effect=lambda r: r), \
             patch.object(gen, "generate_report", return_value=report) as write, \
             patch.object(gen, "review_report_evidence", side_effect=ReviewResponseError("review_retry_exhausted")), \
             patch.object(runner, "save_render_publish_report") as publish, \
             patch.dict(os.environ, {"REPORT_DATE": "", "REPORT_SKIP_EXISTING_DATE": "0", "REPORT_VALIDATION_RETRIES": "2"}):
            with self.assertRaises(ReviewResponseError):
                runner.run_api()
        write.assert_called_once()
        publish.assert_not_called()


if __name__ == "__main__":
    unittest.main()
