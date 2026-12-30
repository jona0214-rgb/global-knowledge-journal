"""No-API replay of the failed 12/30 run's exact issue IDs and classifications.
Synthetic text and verdicts are intentional: production draft was not retained.
"""
import copy
import json
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

import test_passage_index as fixtures
import test_claim_review_v2 as v2
import generate_report as gen
from report_pipeline.claim_evidence import collect_units, refresh_source_usage_notes, source_usage_note, needs_anchor
from report_pipeline.claim_review_contract import structural_candidate, validate_audit_v2
from report_pipeline.local_repair import repair_slots, repair_batches
from report_pipeline.passage_index import PassageIndex, UnsupportedEvidenceError, ReviewResponseError
from report_pipeline.source_evidence import EvidenceError

ISSUE_IDS = [
    ("source.6.0","missing_evidence"),
    ("section.06.1.1","missing_evidence"),("section.06.1.2","missing_evidence"),
    ("section.06.3.0","missing_evidence"),("section.06.3.1","missing_evidence"),
    ("section.06.4.0","missing_evidence"),("section.06.4.1","missing_evidence"),("section.06.4.2","missing_evidence"),
    ("section.04.1.0","claim_numeric_mismatch"),
    ("section.05.1.1","missing_evidence"),("section.05.2.3","insufficient_context"),
    ("section.05.3.1","insufficient_context"),("section.05.3.2","insufficient_context"),
    ("section.05.4.0","missing_evidence"),("section.05.4.1","insufficient_context"),
]
def make_error(ids=ISSUE_IDS):
    err=UnsupportedEvidenceError("replayed issue",field=ids[0][0],code=ids[0][1])
    err.issues=[{"field":uid,"code":code,"classification":"context" if "context" in code else "semantic"} for uid,code in ids]
    return err

def synthetic_report():
    report=fixtures.report_for()
    sentence="이동량은 12% 늘었다."
    bad="이동량은 15% 늘었다."
    report["sections"][0]["body"]=[sentence,bad]
    report["sections"][1]["body"]=[sentence]
    for sid in ("05","06"):
        report["sections"].append({"id":sid,"title":"관찰 결과", "source_keys":["source_2"],
            "body":[" ".join([bad]*4) for _ in range(5)]})
    report["sources"][5]["used_for"]="사례 결과"
    return report

def model_response(obj):
    return SimpleNamespace(id="mock",status="completed",output=[],output_text=json.dumps(obj),usage=None)

class QueueTests(unittest.TestCase):
    def test_logged_15_issues_nine_slots_are_bounded_and_exact(self):
        report=synthetic_report()
        before=copy.deepcopy(report)
        error=make_error()
        slots=repair_slots(report,error)
        self.assertEqual(9,len(slots))
        self.assertEqual(15,sum(len(s["issues"]) for s in slots.values()))
        batches=list(repair_batches(slots))
        self.assertEqual(set(slots),{key for batch in batches for key in batch})
        self.assertTrue(all(len(batch)<=6 for batch in batches))
        client=Mock()
        def respond(**kw):
            payload=json.loads(kw["input"][1]["content"])
            props=kw["text"]["format"]["schema"]["properties"]
            rows={}
            for k in payload["targets"]:
                text="이동량은 12% 늘었다." if not k.startswith("source.") else "검증된 참고 위치"
                rows[k]={"text":text,"passage_ids":[]}
                if "additional_ref_1" in props[k]["properties"]:rows[k].update(additional_ref_1=None,additional_ref_2=None)
            return model_response(rows)
        client.responses.create.side_effect=respond
        with patch.object(gen,"get_openai_client",return_value=client):
            fixed=gen.repair_report_claims(report,fixtures.DOCS,error)
        self.assertEqual(before,report)
        self.assertEqual(4,client.responses.create.call_count)
        self.assertEqual(report["sections"][1],fixed["sections"][1])
        self.assertEqual(report["sections"][0]["body"][0],fixed["sections"][0]["body"][0])
        self.assertEqual("이동량은 12% 늘었다.",fixed["sections"][0]["body"][1])
        print("LOG REPLAY: 15 issue IDs / 9 slots / 4 mocked repair calls / 0 paid calls")

    def test_thirteen_distinct_locations_are_queued(self):
        report=synthetic_report()
        report["sections"][1]["body"]=["관찰 결과"]*5
        ids=ISSUE_IDS+[(f"section.01.{i}.0","missing_evidence") for i in range(1,5)]
        slots=repair_slots(report,make_error(ids))
        self.assertEqual(13,len(slots))
        self.assertTrue(all(len(b)<=6 for b in repair_batches(slots)))
        self.assertTrue(all(not gen.can_route(slot) for key,slot in
            repair_slots(report,make_error([("section.04.1.0","missing_evidence")])).items()))

    def test_code_usage_notes_are_exact_and_not_blanket_exemption(self):
        report=synthetic_report();refresh_source_usage_notes(report)
        units=collect_units(report)
        notes=[u for u in units if u.get("source_usage_reference")]
        self.assertEqual(6,len(notes))
        for u in notes:
            self.assertTrue(structural_candidate(u));self.assertFalse(needs_anchor(u,"nonclaim"))
        self.assertEqual("활용 위치: 04절, 인용·첨언",source_usage_note(report,1))
        report["sources"][5]["used_for"]+=". 습지 면적이 50% 증가했다."
        bad=[u for u in collect_units(report) if u["group"]=="source.6"]
        self.assertTrue(all(not u.get("source_usage_reference") and not structural_candidate(u) for u in bad))
        with self.assertRaises(EvidenceError):
            validate_audit_v2(bad[-1],{"kind":"nonclaim","verdict":"not_applicable","anchors":[]})

    def test_full_packet_context_rejection_does_not_duplicate(self):
        docs=copy.deepcopy(v2.DOCS);index=PassageIndex(docs);client=Mock()
        u=v2.unit("section.06.1.1","근거 부족 설명")
        client.responses.create.return_value=model_response({"claims":{u["id"]:v2.result("insufficient_context","fact","insufficient_context",detail="No evidence")}})
        with patch.object(gen,"collect_units",return_value=[u]),self.assertRaises(UnsupportedEvidenceError):
            gen.review_claim_units(client,{},docs,index,review_cache={})
        self.assertEqual(1,client.responses.create.call_count)

    def test_route_only_general_section_and_exact_alias(self):
        report=synthetic_report();refresh_source_usage_notes(report)
        err=make_error([("section.05.1.1","missing_evidence")])
        client=Mock()
        def response(**kw):
            payload=json.loads(kw["input"][1]["content"])
            alias=payload["originals"]["source_3"]["passages"][0][0]
            return model_response({"section.05.1":{"text":"이동량은 12% 늘었다.","passage_ids":[],"additional_ref_1":alias,"additional_ref_2":None}})
        client.responses.create.side_effect=response
        with patch.object(gen,"get_openai_client",return_value=client):
            out=gen.repair_report_claims(report,fixtures.DOCS,err)
        self.assertEqual(["source_2","source_3"],out["sections"][2]["source_keys"])
        self.assertEqual(report["sections"][0],out["sections"][0])
        self.assertIn("05절",out["sources"][2]["used_for"])
        client.responses.create.side_effect=lambda **kw:model_response({"section.05.1":{"text":"이동량은 12% 늘었다.","passage_ids":[],"additional_ref_1":"invented_id","additional_ref_2":None}})
        with patch.object(gen,"get_openai_client",return_value=client):
            unresolved=gen.repair_report_claims(report,fixtures.DOCS,err)
        self.assertEqual(report["sections"][2],unresolved["sections"][2])
        self.assertEqual(["source_2"],report["sections"][2]["source_keys"])

    def test_code_note_no_model_and_cache_unchanged(self):
        report=synthetic_report()
        refresh_source_usage_notes(report)
        docs=copy.deepcopy(v2.DOCS);idx=PassageIndex(docs)
        notes=[u for u in collect_units(report) if u.get("source_usage_reference")]
        client=Mock();cache={}
        with patch.object(gen,"collect_units",return_value=notes):
            gen.review_claim_units(client,report,docs,idx,review_cache=cache)
            gen.review_claim_units(client,report,docs,idx,review_cache=cache)
        client.responses.create.assert_not_called()
        self.assertEqual(6,len(report["_claim_audit"]))

    def test_198_units_continue_past_nine_slots_and_reuse_unchanged(self):
        # 198 exact synthetic IDs, including all recorded unresolved IDs.
        # No original report text was saved; mocks simulate validated row status.
        ids=[uid for uid,_ in ISSUE_IDS]
        issue_codes=dict(ISSUE_IDS)
        units=[v2.unit(uid, "이동량은 15% 늘었다." if uid=="section.04.1.0" else "관찰 결과",
                       ["source_1"]) for uid in ids]
        units.extend(v2.unit(f"section.02.{i}.0","이동량은 12% 늘었다.",["source_1"]) for i in range(183))
        self.assertEqual(198,len(units))
        docs=copy.deepcopy(v2.DOCS);idx=PassageIndex(docs);client=Mock();cache={}
        first=True; asked=[]
        def response(**kw):
            payload=json.loads(kw["input"][1]["content"]); rows={}
            for u in payload["units"]:
                uid=u["id"];asked.append(uid)
                if first and uid in issue_codes and uid!="section.04.1.0":
                    rows[uid]=v2.result("unsupported","fact","missing_evidence",detail="No evidence")
                else:
                    rows[uid]=v2.result(passages=[payload["documents"]["source_1"]["passages"][0][0]])
            return model_response({"claims":rows})
        client.responses.create.side_effect=response
        with patch.object(gen,"collect_units",return_value=units),self.assertRaises(UnsupportedEvidenceError) as err:
            gen.review_claim_units(client,{},docs,idx,review_cache=cache)
        self.assertEqual(15,len(err.exception.issues))
        self.assertEqual(198,len(set(asked)))
        self.assertEqual(183,sum(isinstance(v,dict) for v in cache.values()))
        first=False;asked.clear()
        changed=[{**u,"text":"이동량은 12% 늘었다."} if u["id"] in issue_codes else u for u in units]
        report={}
        with patch.object(gen,"collect_units",return_value=changed):
            gen.review_claim_units(client,report,docs,idx,review_cache=cache)
        self.assertEqual(set(ids),set(asked))
        self.assertEqual(198,len(report["_claim_audit"]))
        print("SYNTHETIC COVERAGE REPLAY: 183/183 unchanged records reused, 15 corrected, 198/198 audit")

if __name__=="__main__": unittest.main()
