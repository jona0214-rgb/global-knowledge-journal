import copy
import hashlib
import json
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
import generate_report as gen
from report_pipeline.case_evidence import empty_case, has_case
from report_pipeline.source_qualification import (
    QualificationIndex, qualification_schema, unique_object, RECOVERY_CHARS,
    MAX_RECOVERY_DOCS, title_identity, locked_publisher,
)
from report_pipeline.source_documents import finalize_verified_documents, EvidenceError, resolve_document_title
from report_pipeline.source_registry import make_entry, reuse_entry
from test_source_assessment import BODY, doc
from test_source_registry import NOW


def row(packet,key,*,role="context",kind="primary_document", decision="accept",reason="accepted"):
    p=packet[key]
    pid=p["passages"][0][0]
    return {"decision":decision,"kind":kind,"publisher":p.get("publisher") or "Journal",
            "publisher_identity_id":p.get("publisher_identity_id",""),"publisher_passage_id":"","scope":"Documented wetland observations",
            "evidence_passage_id":pid,"case_evidence":{"role":role,
                "name":"Wetland survey" if role in {"firsthand","secondary"} else "",
                "origin":"Field Institute" if role in {"firsthand","secondary"} else ""},
            "case_passage_id":pid if role in {"firsthand","secondary"} else "","reason":reason}


def response(rows):
    return SimpleNamespace(id="mock",status="completed",output_text=json.dumps({"sources":rows}),
            usage=SimpleNamespace(input_tokens=50,output_tokens=10,total_tokens=60),output=[])


class QualificationTests(unittest.TestCase):
    def test_fixed_required_document_keys_and_exact_original_offsets(self):
        docs=[doc(i) for i in range(10)]
        idx=QualificationIndex(docs,"wetlands")
        packet,shown=idx.packet()
        schema=qualification_schema(packet)
        keys=set(packet)
        self.assertEqual(keys,set(schema["properties"]["sources"]["required"]))
        self.assertFalse(schema["properties"]["sources"]["additionalProperties"])
        self.assertTrue(all(sum(len(p[1]) for p in item["passages"])<=4800 for item in packet.values()))
        verdict={"sources":{key:row(packet,key,role="firsthand" if i==0 else "context") for i,key in enumerate(packet)}}
        accepted,pending,reasons=idx.evaluate(packet,shown,verdict)
        self.assertEqual(10,len(accepted));self.assertFalse(pending)
        self.assertTrue(has_case(list(accepted.values())))
        for d in accepted.values():
            start,end=d["qualification_anchor_start"],d["qualification_anchor_end"]
            self.assertEqual(d["anchor_sha256"],hashlib.sha256(d["document_text"][start:end].encode()).hexdigest())
            self.assertTrue(45<=end-start<=240)

    def test_missing_duplicate_unknown_cross_source_and_unshown_ids(self):
        idx=QualificationIndex([doc(i) for i in range(5)],"wetlands")
        packet,shown=idx.packet()
        rows={key:row(packet,key) for key in packet}
        rows.pop("source_1")
        rows["source_2"]["evidence_passage_id"]="not-a-real-id"
        rows["source_3"]["evidence_passage_id"]=rows["source_4"]["evidence_passage_id"]
        hidden=next(idx.alias_by_passage[p.id] for p in idx.index.by_source["source_4"] if idx.alias_by_passage[p.id] not in shown)
        rows["source_4"]["evidence_passage_id"]=hidden
        # Duplicate a single JSON map key; other rows remain usable.
        raw='{"sources":{'+",".join(json.dumps(k)+":"+json.dumps(v) for k,v in rows.items())+',"source_2":'+json.dumps(rows["source_2"])+'}}'
        verdict=json.loads(raw,object_pairs_hook=unique_object)
        accepted,pending,reasons=idx.evaluate(packet,shown,verdict)
        self.assertEqual(["source_5"],list(accepted))
        self.assertEqual({"missing_document_decision","duplicate_or_invalid_document_decision",
                         "evidence_passage_source_mismatch","evidence_passage_not_in_review_input",
                         "accepted"},set(reasons))
        self.assertTrue(all(mode=="repair" for _,mode in pending.values()))
        rows["source_2"]["evidence_passage_id"]="invented"
        _,_,errs=idx.evaluate(packet,shown,{"sources":rows})
        self.assertEqual(1,errs["evidence_unknown_passage_id"])

    def test_publisher_locked_or_exact_original_identity_and_title_conflict(self):
        d=doc(0);d["title"]="Search title variant unrelated spelling"
        d["document_metadata"]["citation_title"]=["Actual Study Title"]
        idx=QualificationIndex([d],"wetland")
        packet,shown=idx.packet()
        r=row(packet,"source_1");r["publisher"]="Invented publisher"
        accepted,_,_=idx.evaluate(packet,shown,{"sources":{"source_1":r}})
        self.assertEqual("Actual Study Title",accepted["source_1"]["title"])
        self.assertEqual("Journal",accepted["source_1"]["publisher"])
        self.assertEqual("Actual Study Title",resolve_document_title({"title":"Search title"},d["document_metadata"],{}))
        conflict=copy.deepcopy(d);conflict["doi_check"]["title"]=["Entirely Different Publication"]
        self.assertEqual("title_identity_conflict",title_identity(conflict)[1])
        unknown=copy.deepcopy(d);unknown["document_metadata"]={}
        self.assertEqual("title_not_verified_in_original",title_identity(unknown)[1])
        d2=doc(1);d2["document_metadata"].pop("citation_journal_title")
        body="Published by Wetland Institute. "+BODY
        d2["document_text"]=body;d2["document_sha256"]=hashlib.sha256(body.encode()).hexdigest()
        idx=QualificationIndex([d2],"wetland");pkt,ids=idx.packet()
        r=row(pkt,"source_1");r["publisher"]="Wetland Institute";r["publisher_passage_id"]=pkt["source_1"]["passages"][0][0]
        ok,_,_=idx.evaluate(pkt,ids,{"sources":{"source_1":r}})
        self.assertEqual("Wetland Institute",ok["source_1"]["publisher"])
        r["publisher"]="Invented organization"
        no,_,why=idx.evaluate(pkt,ids,{"sources":{"source_1":r}})
        self.assertFalse(no);self.assertEqual(1,why["publisher_not_in_original_passage"])

    def test_invalid_case_role_and_anchor_retains_verified_context_only(self):
        docs=[doc(i) for i in range(6)]
        idx=QualificationIndex(docs,"wetland");pkt,ids=idx.packet()
        rows={k:row(pkt,k) for k in pkt}
        rows["source_1"]=row(pkt,"source_1",role="secondary",kind="primary_document")
        rows["source_2"]=row(pkt,"source_2",role="firsthand")
        rows["source_2"]["case_passage_id"]=rows["source_3"]["evidence_passage_id"]
        accepted,pending,why=idx.evaluate(pkt,ids,{"sources":rows})
        self.assertEqual(6,len(accepted));self.assertFalse(has_case(list(accepted.values())))
        self.assertEqual(empty_case(),accepted["source_1"]["case_evidence"])
        self.assertEqual(2,why["accepted_context_pending_case"])
        self.assertEqual(2,len(pending))
        with self.assertRaises(EvidenceError):
            finalize_verified_documents(list(accepted.values()))
        rows["source_1"]=row(pkt,"source_1",role="firsthand")
        accepted,_,_=idx.evaluate(pkt,ids,{"sources":rows})
        self.assertTrue(has_case(list(accepted.values())))

    def test_only_failed_document_repaired_with_same_compact_evidence(self):
        docs=[doc(i) for i in range(3)]
        seen=[]
        def ask(client,topic,payload,targets):
            seen.append(copy.deepcopy(payload))
            rows={k:row(payload,k,role="firsthand" if k=="source_1" else "context") for k in payload}
            if len(seen)==1:
                rows.pop("source_2")
                rows["source_3"]["decision"]="reject"
                rows["source_3"]["reason"]="unrelated"
            return response(rows)
        callback=Mock()
        budget={"remaining_expansions":2}
        with patch.object(gen,"request_source_assessment",side_effect=ask):
            accepted=gen.assess_source_documents(Mock(),"wetland",docs,budget=budget,on_qualified=callback)
        self.assertEqual(2,len(accepted));self.assertEqual(["source_2"],list(seen[1]))
        self.assertEqual(seen[0]["source_2"]["passages"],seen[1]["source_2"]["passages"])
        self.assertEqual("missing_document_decision",seen[1]["source_2"]["previous_error"])
        self.assertEqual(2,budget["remaining_expansions"])
        self.assertEqual(0,budget["remaining_repairs"])
        self.assertEqual(2,callback.call_count)

    def test_real_excerpt_gap_expands_only_bounded_passages_never_entire_original(self):
        docs=[doc(i) for i in range(5)]
        seen=[]
        def ask(client,topic,payload,targets):
            seen.append(copy.deepcopy(payload))
            rows={k:row(payload,k,role="firsthand") for k in payload}
            if len(seen)==1:
                for r in rows.values():r.update(decision="needs_more",kind="unknown",reason="insufficient_excerpt")
            return response(rows)
        budget={"remaining_expansions":2}
        with patch.object(gen,"request_source_assessment",side_effect=ask):
            accepted=gen.assess_source_documents(Mock(),"wetland",docs,budget=budget)
            # Shared run recovery budget is exhausted; a separate batch still gets one initial response.
            gen.assess_source_documents(Mock(),"wetland",docs,budget=budget)
        self.assertTrue(accepted)
        self.assertEqual(3,len(seen))
        self.assertLessEqual(len(seen[1]),MAX_RECOVERY_DOCS)
        self.assertLessEqual(sum(len(p[1]) for d in seen[1].values() for p in d["passages"]),RECOVERY_CHARS)
        for k,d in seen[1].items():
            self.assertGreater(len(d["passages"]),len(seen[0][k]["passages"]))
            self.assertTrue(d["partial_view"])
        self.assertEqual(0,budget["remaining_repairs"])

    def test_recovery_bad_response_does_not_discard_valid_compact_decisions(self):
        docs=[doc(i) for i in range(2)];seen=[]
        def ask(client,topic,payload,targets):
            seen.append(payload)
            if len(seen)==2:
                return response({})
            return response({"source_1":row(payload,"source_1",role="firsthand")})
        callback=Mock()
        with patch.object(gen,"request_source_assessment",side_effect=ask):
            accepted=gen.assess_source_documents(Mock(),"wetland",docs,on_qualified=callback)
        self.assertEqual([docs[0]["url"]],[d["url"] for d in accepted])
        callback.assert_called_once()
        registered=make_entry(accepted[0],NOW,100,1)
        self.assertIsNotNone(registered)
        self.assertIsNotNone(reuse_entry(registered,docs[0]))

    def test_no_repair_when_count_and_case_ready(self):
        docs=[doc(i) for i in range(8)]
        def ask(client,topic,payload,targets):
            rows={k:row(payload,k,role="firsthand" if i==0 else "context") for i,k in enumerate(payload) if i<6}
            return response(rows)
        with patch.object(gen,"request_source_assessment",side_effect=ask) as req:
            selected=gen.assess_source_documents(Mock(),"wetland",docs)
        self.assertEqual(6,len(selected));req.assert_called_once()

    def test_actual_request_has_fixed_required_keys_shared_definition_and_short_aliases(self):
        idx=QualificationIndex([doc(i) for i in range(12)],"wetland")
        pkt,shown=idx.packet()
        client=Mock()
        client.responses.create.return_value=response({})
        gen.request_source_assessment(client,"wetland",pkt)
        call=client.responses.create.call_args.kwargs
        schema=call["text"]["format"]["schema"]
        self.assertEqual(list(pkt),schema["properties"]["sources"]["required"])
        self.assertEqual({"$ref":"#/$defs/decision"},schema["properties"]["sources"]["properties"]["source_1"])
        self.assertTrue(all(alias.startswith("q") and "p" in alias for alias in shown))
        payload=json.loads(call["input"][1]["content"])
        self.assertEqual(pkt,payload["documents"])

    def test_missing_case_fields_do_not_discard_valid_context(self):
        idx=QualificationIndex([doc(0)],"wetland");pkt,ids=idx.packet()
        r=row(pkt,"source_1")
        r.pop("case_evidence");r.pop("case_passage_id")
        accepted,pending,reasons=idx.evaluate(pkt,ids,{"sources":{"source_1":r}})
        self.assertEqual(empty_case(),accepted["source_1"]["case_evidence"])
        self.assertEqual(("case_fields_missing","case_repair"),pending["source_1"])
        self.assertEqual(1,reasons["accepted_context_pending_case"])

    def test_malformed_short_full_view_repaired_without_raw_debug_artifact(self):
        d=doc(0)
        d["document_text"]="Official Wetland Institute source with verified project observations, responsibly presented with limits. "*4
        d["document_sha256"]=hashlib.sha256(d["document_text"].encode()).hexdigest()
        seen=[]
        def ask(client,topic,packet,targets):
            seen.append(packet)
            if len(seen)==1:
                invalid=response({})
                invalid.output_text="{not-json"
                return invalid
            return response({"source_1":row(packet,"source_1",role="firsthand")})
        with patch.object(gen,"request_source_assessment",side_effect=ask), patch.object(gen,"save_api_response_debug") as save:
            accepted=gen.assess_source_documents(Mock(),"wetland",[d])
        self.assertEqual(1,len(accepted));self.assertEqual(2,len(seen))
        save.assert_not_called()
        self.assertEqual(seen[0]["source_1"]["passages"],seen[1]["source_1"]["passages"])

    def test_ten_category_mock_decisions_kept_separate_from_wrong_evidence(self):
        # Synthetic fixture labels deliberately model semantic reviewer input;
        # this checks transport/binding, not actual LLM editorial accuracy.
        subjects=["물리","기술","생태","환경","문화","미술","언어","사회","경제","철학"]
        documents=[]
        for i,topic in enumerate(subjects):
            d=doc(i)
            body=(f"{topic} 분야의 확인 가능한 기관 원문입니다. 해당 주제에 대한 기록과 설명의 범위와 제한을 명확히 서술합니다. ")*8
            d["document_text"]=body;d["document_sha256"]=hashlib.sha256(body.encode()).hexdigest()
            d["title"]=f"{topic} 자료";d["document_metadata"]["citation_title"]=[d["title"]]
            documents.append(d)
        idx=QualificationIndex(documents,"교육 자료");pkt,ids=idx.packet()
        rows={k:row(pkt,k) for k in pkt}
        for i in range(1,11,2):
            rows[f"source_{i}"]["evidence_passage_id"]=rows[f"source_{i+1}"]["evidence_passage_id"]
        ok,pending,why=idx.evaluate(pkt,ids,{"sources":rows})
        self.assertEqual(5,len(ok));self.assertEqual(5,why["evidence_passage_source_mismatch"])
        self.assertEqual(5,len(pending))


if __name__=="__main__":
    unittest.main()
