import copy
import hashlib
import json
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import Mock,patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
import generate_report as gen
from report_pipeline.case_reassessment import CaseReviewPacket,new_budget,pick_documents,proof_valid,MAX_REVIEW_CHARS,schema,_matches_model_schema
from reproduce_case_review import model_fixture_row
from report_pipeline.case_evidence import empty_case,has_case,qualified_case
from report_pipeline.document_identity import make_record
from report_pipeline.source_registry import make_entry,reuse_entry
from report_pipeline.cache_url import normalize_cache_url
from test_source_registry import doc,NOW,candidates_response

def original(i, research=False, generic=False):
    d=doc(i)
    title="Oak Marsh restoration project" if not research else "Original field study of Oak Marsh restoration project"
    publisher="Marsh Authority" if not research else "Ecology Journal"
    if generic:
        title=f"General knowledge source {i}"
        text=("This educational introduction describes ecosystems, habitat, general vegetation and environmental principles. "*10)
    elif research:
        text=("Oak Marsh restoration project in 2021 was studied by A. Researcher and the Field Institute. "+
              "This study conducted field measurements in three restored areas under a consistent sampling protocol. "+
              "The field campaign established transects and quadrats; researchers recorded their observations throughout the spring. "+
              "The results documented changes in vegetation and observed differences between the monitored areas. "+
              "The study states important limitations concerning comparisons across different environmental conditions. ")*5
    else:
        text=("Oak Marsh restoration project in 2021 was completed by Marsh Authority. "+
              "Marsh Authority carried out the restoration project in partnership with local agencies. "+
              "Workers restored damaged habitat and installed new water control measures in the designated marsh. "+
              "Monitoring recorded additional habitat following completion, and the authority published the actual results. ")*5
    d.update(title=title,publisher=publisher,kind="scholarly_review" if research else "official_report",
             document_text=text,document_sha256=hashlib.sha256(text.encode()).hexdigest(),
             document_metadata={"citation_title":[title],("citation_journal_title" if research else "citation_publisher"):[publisher],"citation_author":["A. Researcher"] if research else []},
             publisher_identity=make_record(publisher,"journal" if research else "publisher","citation_journal_title" if research else "citation_publisher"),source_origins=[],
             qualification_anchor_start=0,qualification_anchor_end=100,anchor_sha256=hashlib.sha256(text[:100].encode()).hexdigest())
    return d

def choose(p,pattern,other=None):
    import re
    return next(k for k,t in p["passages"] if re.search(pattern,t,re.I) and k!=other)

def row(p,research=False):
    case=choose(p,"Oak Marsh")
    origin=choose(p,"carried out|conducted|Field Institute")
    detail=choose(p,"completed|restored|recorded|documented")
    mi=choose(p,"sampling|transects|field measurements") if research else ""
    ri=choose(p,"results documented|observed differences",mi) if research else ""
    return dict(kind="primary_research" if research else p["prior_kind"],role="firsthand",name="Oak Marsh restoration project",
        origin="A. Researcher" if research else "Marsh Authority",reason="case_confirmed",
        scope="specific_actual",time_basis="period",action_status="completed",target="Oak Marsh",
        actor="A. Researcher" if research else "Marsh Authority",period="2021",
        action="conducted field measurements" if research else "was completed",
        outcome="results documented changes" if research else "recorded additional habitat",
        actor_id=choose(p,r"A\. Researcher" if research else "Marsh Authority"),
        target_id=choose(p,"Oak Marsh"),period_id=choose(p,"2021"),
        action_id=choose(p,"conducted field measurements" if research else "was completed"),
        case_id=case,origin_id=origin,detail_id=choose(p,"results documented changes" if research else "recorded additional habitat"),methods_id=mi,results_id=ri)

def row_for_research_outcome(p):
    mi=choose(p,"sampling|transects|field measurements")
    ri=choose(p,"results indicated|increased significantly",mi)
    return dict(kind="primary_research",role="firsthand",name="Oak Marsh restoration project",
        origin="A. Researcher",reason="case_confirmed",scope="specific_actual",time_basis="period",
        action_status="observed",target="Oak Marsh",actor="A. Researcher",period="2021",
        action="conducted field measurements",outcome="species richness increased significantly",
        actor_id=choose(p,r"A\. Researcher"),target_id=choose(p,"Oak Marsh"),period_id=choose(p,"2021"),
        action_id=choose(p,"conducted field measurements"),case_id=choose(p,"Oak Marsh"),
        origin_id=choose(p,"conducted|Field Institute"),detail_id=choose(p,"species richness increased significantly"),methods_id=mi,results_id=ri)


class CaseReviewTests(unittest.TestCase):
    def test_official_source_case_and_wrong_review_kind_recovered(self):
        docs=[original(1),original(2,research=True)]
        p=CaseReviewPacket(docs,"wetland ecology")
        result,why=p.evaluate({"sources":{"source_1":row(p.packet["source_1"]),"source_2":row(p.packet["source_2"],True)}})
        self.assertEqual(2,len(result),why)
        self.assertTrue(has_case(result))
        self.assertEqual("primary_research",result[1]["kind"])
        for a,b in zip(result,docs):
            self.assertEqual(a["title"],b["title"])
            self.assertEqual(a["anchor_sha256"],b["anchor_sha256"])
            self.assertTrue(proof_valid(a["case_review_proof"],a["kind"],a["case_evidence"],a["document_text"]))
    def test_reject_fabricated_case_cross_source_and_repost(self):
        docs=[original(1),original(2,research=True)]
        p=CaseReviewPacket(docs,"wetlands")
        a=row(p.packet["source_1"]);b=row(p.packet["source_2"],True)
        a["case_id"]=b["case_id"];b["name"]="Invented project"
        out,why=p.evaluate({"sources":{"source_1":a,"source_2":b}})
        self.assertFalse(out);self.assertEqual(1,why["passage_source_mismatch"]);self.assertEqual(1,why["case_name_not_grounded"])
        docs[0]["source_origins"]=[make_record("Different actual issuer","article_origin","body_attribution")]
        p=CaseReviewPacket(docs[:1],"wetlands");out,why=p.evaluate({"sources":{"source_1":row(p.packet["source_1"])}})
        self.assertFalse(out);self.assertEqual(1,why["reposted_original"])
    def test_generic_and_missing_original_methods_remain_context(self):
        b=new_budget()
        self.assertEqual([],pick_documents([original(1,generic=True)],b))
        p=CaseReviewPacket([original(2,research=True)],"wetlands")
        r=row(p.packet["source_1"],True);r["results_id"]=r["methods_id"]
        changes,why=p.evaluate({"sources":{"source_1":r}})
        self.assertFalse(changes);self.assertEqual(1,why["methods_results_same_anchor"])
        r=row(p.packet["source_1"],True);r["origin"]="Ecology Journal"
        changes,why=p.evaluate({"sources":{"source_1":r}})
        self.assertFalse(changes);self.assertEqual(1,why["research_origin_is_publisher"])
    def test_cache_stores_and_revalidates_separate_proof(self):
        d=original(1)
        p=CaseReviewPacket([d],"wetlands");changes,_=p.evaluate({"sources":{"source_1":row(p.packet["source_1"])}})
        upgraded=changes[0];entry=make_entry(upgraded,NOW,1,1)
        self.assertIsNotNone(entry);self.assertEqual(upgraded["case_review_proof"],entry["case_review_proof"])
        self.assertTrue(reuse_entry(entry,d))
        malformed=copy.deepcopy(entry);malformed["case_review_proof"]["anchors"]["origin"]["sha256"]="0"*64
        self.assertIsNone(reuse_entry(malformed,d))
    def test_one_reassessment_before_more_search(self):
        docs=[original(i,generic=i!=1) for i in range(1,7)]
        # distinct bodies for dedup; preserve verified original hashes.
        for i,d in enumerate(docs):
            if i:
                d["document_text"]=" ".join(f"Educational domain {i} element {j} concept {j*i*i} describes habitat and environment." for j in range(60))
                d["document_sha256"]=hashlib.sha256(d["document_text"].encode()).hexdigest()
        client=Mock();client.responses.create.side_effect=[candidates_response(range(1,7))]
        def reply(*args,**kwargs):
            if kwargs.get("tools"):return candidates_response(range(1,7))
            packet=json.loads(kwargs["input"][1]["content"])["documents"]
            return SimpleNamespace(id="case-mock",status="completed",output=[],usage=SimpleNamespace(input_tokens=100,output_tokens=20,total_tokens=120),output_text=json.dumps({"sources":{key:model_fixture_row(row(p),p) for key,p in packet.items()}}))
        client.responses.create.side_effect=reply
        with patch.object(gen,"retrieve_candidates",side_effect=lambda cs,**kw:[d for c in cs for d in docs if d["url"]==c["url"]]),patch.object(gen,"assess_source_documents",side_effect=lambda c,t,d,**kw:d),patch.object(gen,"discover_external_candidates",return_value=[]) as ext:
            chosen=gen.research_report_sources(client,"2026-12-29","wetlands")
        self.assertEqual(6,len(chosen));self.assertTrue(has_case(chosen))
        self.assertEqual(2,client.responses.create.call_count)
        ext.assert_not_called()
    def test_review_budget_and_packet_integrity(self):
        docs=[original(i,research=bool(i%2)) for i in range(1,12)]
        b=new_budget();selected=pick_documents(docs,b)
        self.assertLessEqual(len(selected),3)
        p=CaseReviewPacket(selected,"wetlands",b["remaining_chars"])
        self.assertLessEqual(p.chars,MAX_REVIEW_CHARS)
        for key,v in p.packet.items():
            for pid,t in v["passages"]:
                self.assertEqual(t,p.index.resolve(key,pid,allowed_ids=p.shown).text)
        b["remaining_requests"]=0
        self.assertFalse(pick_documents(docs,b))
    def test_generic_program_and_planned_case_fail_even_with_valid_passages(self):
        specimen=original(1)
        generic=copy.deepcopy(specimen)
        generic["title"]="습지연구"
        generic["document_text"]=specimen["document_text"].replace("Oak Marsh restoration project","습지연구").replace("Oak Marsh","내륙습지")
        generic["document_sha256"]=hashlib.sha256(generic["document_text"].encode()).hexdigest()
        p=CaseReviewPacket([generic],"wetlands")
        actual=p.packet["source_1"]["passages"]
        def find(q):return next(k for k,t in actual if q in t)
        r=dict(kind="official_report",role="firsthand",name="습지연구",origin="Marsh Authority",reason="case_confirmed",
              scope="specific_actual",time_basis="period",action_status="completed",actor="Marsh Authority",target="습지연구",period="2021",action="was completed",outcome="recorded additional habitat",
              case_id=find("습지연구"),origin_id=find("Marsh Authority"),actor_id=find("Marsh Authority"),target_id=find("습지연구"),period_id=find("2021"),action_id=find("was completed"),detail_id=find("recorded additional habitat"),methods_id="",results_id="")
        changes,why=p.evaluate({"sources":{"source_1":r}})
        self.assertFalse(changes);self.assertEqual(1,why["generic_case_or_target"])
        normal=CaseReviewPacket([specimen],"wetlands");r=row(normal.packet["source_1"]);r["scope"]="planned_only"
        changes,why=normal.evaluate({"sources":{"source_1":r}})
        self.assertFalse(changes);self.assertEqual(1,why["not_specific_actual_case"])

    def test_specificity_requires_literal_period_action_target_and_outcome(self):
        p=CaseReviewPacket([original(1)],"wetlands")
        r=row(p.packet["source_1"]);r["period"]="1999"
        changes,why=p.evaluate({"sources":{"source_1":r}})
        self.assertFalse(changes);self.assertEqual(1,why["ungrounded_period"])
        r=row(p.packet["source_1"]);r["outcome"]="was completed";r["detail_id"]=r["action_id"];r["outcome"]="will restore habitat"
        changes,why=p.evaluate({"sources":{"source_1":r}})
        self.assertFalse(changes);self.assertEqual(1,why["ungrounded_outcome"])
        r=row(p.packet["source_1"]);r["case_id"]=r["detail_id"]
        # Literal body link to the target/name, rather than title by itself.
        if "Oak Marsh" not in next(t for k,t in p.packet["source_1"]["passages"] if k==r["case_id"]):
            self.assertFalse(p.evaluate({"sources":{"source_1":r}})[0])

    def test_case_label_tolerance_keeps_only_original_common_named_span(self):
        p=CaseReviewPacket([original(1)],"wetlands")
        base=row(p.packet["source_1"])
        variants=[
            ("Oak Marsh habitat recovery programme","Oak Marsh wetland"),
            ("Oak Marsh restoration project","Oak-Marsh habitat"),
            ("Oak-Marsh recovery","Oak Marsh restoration"),
        ]
        for name,target in variants:
            with self.subTest(name=name,target=target):
                r={**base,"name":name,"target":target}
                out,why=p.evaluate({"sources":{"source_1":r}})
                self.assertEqual(1,len(out),why)
                self.assertEqual("Oak Marsh",out[0]["case_evidence"]["name"])
                self.assertEqual(1,why["case_identity_label_normalized"])
                proof=out[0]["case_review_proof"]
                self.assertTrue(proof_valid(proof,out[0]["kind"],out[0]["case_evidence"],out[0]["document_text"],require_specific=True))
                loc=proof["specificity"]["literals"]["target"]
                self.assertEqual("Oak Marsh",out[0]["document_text"][loc["start"]:loc["end"]])
        # Generic suffix or contradictory / invented specific name cannot substitute.
        for name,target in [("Invented Marsh restoration","Oak Marsh restoration"),("Oak Marsh restoration project","Pine Marsh wetland"),("Oak Marsh restoration project","restoration project")]:
            self.assertFalse(p.evaluate({"sources":{"source_1":{**base,"name":name,"target":target}}})[0])
        # Normalized name still cannot excuse fabricated action, period or result.
        for field,value in [("period","1999"),("action","removed dams"),("outcome","recorded 500 animals")]:
            r={**base,"name":"Oak Marsh recovery","target":"Oak Marsh wetland",field:value}
            self.assertFalse(p.evaluate({"sources":{"source_1":r}})[0])

    def test_verified_official_alias_not_domain_only_and_actor_receipt(self):
        from report_pipeline.source_documents import extract_document
        from report_pipeline.document_identity import publisher_proof
        from report_pipeline.case_specificity import official_alias_matches
        url="https://www.fws.gov/project/prime-hook"
        body=("Prime Hook National Wildlife Refuge restoration project in 2016 was completed. "
              "The restoration project repaired breached marshes and reconstructed dunes at Prime Hook National Wildlife Refuge. "
              "The restored marshes created additional habitat and the project completed shoreline repairs. ")*5
        raw=f'<html><head><title>Prime Hook National Wildlife Refuge | U.S. Fish &amp; Wildlife Service</title></head><body><header><img alt="U.S. Fish &amp; Wildlife Service"></header><main><h1>Prime Hook National Wildlife Refuge</h1><p>{body}</p></main></body></html>'.encode()
        meta,text=extract_document(raw,"text/html",document_url=url)
        d=original(1);d.update(url=url,document_url=url,title="Prime Hook National Wildlife Refuge",publisher="U.S. Fish & Wildlife Service",
            document_text=text,document_sha256=hashlib.sha256(text.encode()).hexdigest(),document_metadata=meta)
        d["publisher_identity"]=publisher_proof(d)[0]
        self.assertTrue(official_alias_matches(d,"U.S. Fish and Wildlife Service"))
        spoof={**d,"document_url":"https://example.org/a"}
        self.assertFalse(official_alias_matches(spoof,"U.S. Fish and Wildlife Service"))
        p=CaseReviewPacket([d],"wetlands");pp=p.packet["source_1"]
        r=dict(kind="official_report",role="firsthand",name="Prime Hook National Wildlife Refuge",origin="U.S. Fish and Wildlife Service",reason="case_confirmed",
            scope="specific_actual",time_basis="period",action_status="completed",actor="U.S. Fish and Wildlife Service",target="Prime Hook National Wildlife Refuge",period="2016",action="was completed",outcome="created additional habitat",
            case_id=choose(pp,"Prime Hook"),origin_id=choose(pp,"was completed"),actor_id=choose(pp,"was completed"),target_id=choose(pp,"Prime Hook"),period_id=choose(pp,"2016"),action_id=choose(pp,"was completed"),detail_id=choose(pp,"created additional habitat"),methods_id="",results_id="")
        changes,why=p.evaluate({"sources":{"source_1":r}})
        self.assertEqual(1,len(changes),why)
        compact,_=p.model_view()
        from report_pipeline.document_identity import org_key
        live_row=copy.deepcopy(r)
        live_row["actor"]=live_row["origin"]=d["publisher"]
        _,lookup=p.model_view()
        reverse={pid:short for short,pid in lookup["source_1"].items()}
        from report_pipeline.case_reassessment import ANCHORS
        for field in ANCHORS:
            if live_row[field]:live_row[field]=reverse[live_row[field]]
        valid=model_fixture_row(live_row,compact["source_1"])
        self.assertTrue(_matches_model_schema({"sources":{"source_1":valid}},schema(compact),schema(compact)["$defs"]))
        out,why=p.evaluate_model({"sources":{"source_1":valid}})
        self.assertEqual(1,len(out),why)
        proof=changes[0]["case_review_proof"]
        self.assertIn("issuer_identity_id",proof["specificity"]["literals"]["actor"])
        self.assertTrue(proof_valid(proof,changes[0]["kind"],changes[0]["case_evidence"],text,require_specific=True,publisher_identity=d["publisher_identity"]))
        tamper=copy.deepcopy(proof);tamper["specificity"]["literals"]["actor"]["issuer_identity_sha256"]="0"*64
        self.assertFalse(proof_valid(tamper,changes[0]["kind"],changes[0]["case_evidence"],text,require_specific=True,publisher_identity=d["publisher_identity"]))

    def test_initial_qualification_case_only_a_lead_and_old_proof_not_current(self):
        from report_pipeline.case_reassessment import defer_initial_case
        d=original(1)
        d["case_evidence"]={"role":"firsthand","name":"Oak Marsh restoration project","origin":"Marsh Authority"}
        d.update(core_anchor_sha256=d["anchor_sha256"],core_anchor_start=0,core_anchor_end=100)
        self.assertEqual(empty_case(),defer_initial_case(d)["case_evidence"])
        self.assertFalse(proof_valid({},d["kind"],d["case_evidence"],require_specific=True))
        self.assertEqual("Oak Marsh restoration project",defer_initial_case(d)["case_hint"])

    def test_research_observed_outcome_does_not_require_execution_verb_in_result(self):
        d=original(1,research=True)
        d["document_text"]=d["document_text"].replace("The results documented changes in vegetation and observed differences between the monitored areas.","The results indicated species richness increased significantly and vegetation diversity improved markedly.")
        d["document_sha256"]=hashlib.sha256(d["document_text"].encode()).hexdigest()
        p=CaseReviewPacket([d],"wetlands")
        raw=p.packet["source_1"]
        base=row_for_research_outcome(raw)
        changed,why=p.evaluate({"sources":{"source_1":base}})
        self.assertEqual(1,len(changed),why)
        self.assertEqual("primary_research",changed[0]["kind"])

    def test_model_contract_roundtrip_preserves_all_original_evidence(self):
        p=CaseReviewPacket([original(1),original(2,research=True)],"wetlands")
        compact,lookup=p.model_view()
        ids=[pid for d in compact.values() for pid,_ in d["passages"]]
        self.assertEqual(len(ids),len(set(ids)))
        self.assertTrue(all(pid.startswith("p") and pid[1:].isdigit() for pid in ids))
        legacy={"sources":{key:row(item,key=="source_2") for key,item in p.packet.items()}}
        live={"sources":{key:model_fixture_row(row(item,key=="source_2"),item) for key,item in compact.items()}}
        contract=schema(compact)
        self.assertTrue(_matches_model_schema(live,contract,contract["$defs"]))
        old,why=p.evaluate(legacy);self.assertEqual(2,len(old),why)
        new,why=p.evaluate_model(live);self.assertEqual(2,len(new),why)
        self.assertEqual([x["case_evidence"] for x in old],[x["case_evidence"] for x in new])
        for a,b in zip(old,new):
            self.assertEqual(a["case_review_proof"]["anchors"],b["case_review_proof"]["anchors"])
            self.assertTrue(proof_valid(b["case_review_proof"],b["kind"],b["case_evidence"],b["document_text"],require_specific=True))
            for field in ("period","action","outcome"):
                receipt=b["case_review_proof"]["specificity"]["literals"][field]
                self.assertTrue(b["document_text"][receipt["start"]:receipt["end"]])
                self.assertNotIn(field,live["sources"]["source_1"]["evidence"])
        for key,item in compact.items():
            for short,txt in item["passages"]:
                self.assertEqual(txt,p.index.resolve(key,lookup[key][short],allowed_ids=p.shown).text)
        self.assertLess(len(json.dumps(compact)),len(json.dumps(p.packet)))

    def test_model_contract_rejects_unknown_cross_source_missing_and_empty_ids(self):
        p=CaseReviewPacket([original(1),original(2,research=True)],"wetlands")
        data,_=p.model_view()
        live={"sources":{key:model_fixture_row(row(item,key=="source_2"),item) for key,item in data.items()}}
        contract=schema(data)
        for field,value in [("case_id","p99999"),("case_id",live["sources"]["source_2"]["evidence"]["case_id"]),("origin_id","")]:
            bad=copy.deepcopy(live);bad["sources"]["source_1"]["evidence"][field]=value
            self.assertFalse(_matches_model_schema(bad,contract,contract["$defs"]))
            out,why=p.evaluate_model(bad)
            self.assertEqual(1,len(out));self.assertEqual("primary_research",out[0]["kind"])
            self.assertEqual(1,why["invalid_case_model_contract"])
        for key,field in [("source_1","target_id"),("source_2","methods_id"),("source_2","results_id")]:
            bad=copy.deepcopy(live)
            if field=="target_id":del bad["sources"][key]["evidence"][field]
            else:del bad["sources"][key][field]
            self.assertFalse(_matches_model_schema(bad,contract,contract["$defs"]))
            out,why=p.evaluate_model(bad)
            self.assertEqual(1,len(out));self.assertEqual(1,why["invalid_case_model_contract"])

    def test_model_context_cannot_have_spurious_case_fields(self):
        p=CaseReviewPacket([original(1)],"wetlands")
        data,_=p.model_view()
        valid={"sources":{"source_1":{"decision":"context","scope":"general_program","reason":"insufficient_case"}}}
        contract=schema(data)
        self.assertTrue(_matches_model_schema(valid,contract,contract["$defs"]))
        out,why=p.evaluate_model(valid)
        self.assertFalse(out);self.assertEqual({"insufficient_case":1},why)
        bad=copy.deepcopy(valid);bad["sources"]["source_1"]["name"]="Programme"
        self.assertFalse(_matches_model_schema(bad,contract,contract["$defs"]))
        self.assertEqual({"invalid_case_model_contract":1},p.evaluate_model(bad)[1])
        bad=copy.deepcopy(valid);bad["sources"]["source_1"]["scope"]="specific_actual"
        self.assertFalse(_matches_model_schema(bad,contract,contract["$defs"]))

    def test_model_choices_do_not_replace_grounding_or_original_methods_guard(self):
        p=CaseReviewPacket([original(2,research=True)],"wetlands")
        data,_=p.model_view()
        valid=model_fixture_row(row(data["source_1"],True),data["source_1"])
        bad={**valid,"evidence":{**valid["evidence"],"period":"1999"}}
        self.assertEqual({"invalid_case_model_contract":1},p.evaluate_model({"sources":{"source_1":bad}})[1])
        # Schema enforces shown IDs; semantic checks still enforce distinct methods and results.
        method_ids=set(data["source_1"]["passage_groups"]["methods"])
        result_ids=set(data["source_1"]["passage_groups"]["results"])
        both=method_ids&result_ids
        if both:
            shared=next(iter(both))
            same={**valid,"methods_id":shared,"results_id":shared}
            self.assertEqual({"methods_results_same_anchor":1},p.evaluate_model({"sources":{"source_1":same}})[1])
        correction={"decision":"research_context","scope":"insufficient_case","methods_id":valid["methods_id"],"results_id":valid["results_id"]}
        out,why=p.evaluate_model({"sources":{"source_1":correction}})
        self.assertEqual(1,len(out),why)
        self.assertEqual("context",out[0]["case_evidence"]["role"])

    def test_passage_fact_selection_preserves_original_and_blocks_nonactual(self):
        from report_pipeline.case_specificity import original_fact_span
        text="The restoration was completed in 2016. Monitoring recorded 120 hectares. More work is planned in 2027."
        self.assertEqual("2016",original_fact_span(text,"period"))
        self.assertEqual("The restoration was completed in 2016.",original_fact_span(text,"action"))
        self.assertTrue(original_fact_span(text,"outcome") in text)
        self.assertFalse(original_fact_span("Published online in 2025. Copyright 2026.","period"))
        self.assertFalse(original_fact_span("The project will be completed in 2027.","action"))
        self.assertFalse(original_fact_span("The project was not completed in 2021.","action"))
        self.assertFalse(original_fact_span("Expected results may be recorded in 2028.","outcome"))
        self.assertFalse(original_fact_span("Results and discussion of general wetlands.","outcome"))
        self.assertFalse(original_fact_span("The project was not yet completed.","outcome"))
        self.assertTrue("AB-123" in original_fact_span("The agency recorded ID AB-123.","period","record_identifier"))
        p=CaseReviewPacket([original(1)],"wetlands")
        data,_=p.model_view()
        fixture=model_fixture_row(row(data["source_1"]),data["source_1"])
        for field,value in [("period","1999"),("action","performed invented action"),("outcome","recorded 500 animals")]:
            bad=copy.deepcopy(fixture)
            bad["evidence"][field]=value
            self.assertEqual({"invalid_case_model_contract":1},p.evaluate_model({"sources":{"source_1":bad}})[1])
        for field,label in [("period_id","time_fact"),("action_id","executed_fact"),("detail_id","observed_fact")]:
            # Non-evidence IDs must not be legal selections merely because
            # they are in the same original document.
            other=next((pid for pid,_ in data["source_1"]["passages"] if pid not in data["source_1"]["passage_groups"][label]),None)
            if other:
                bad=copy.deepcopy(fixture);bad["evidence"][field]=other
                self.assertEqual({"invalid_case_model_contract":1},p.evaluate_model({"sources":{"source_1":bad}})[1])

    def test_document_owned_identity_selection_and_source_type_lock(self):
        p=CaseReviewPacket([original(1),original(2,research=True)],"wetlands")
        data,_=p.model_view()
        authority,study=data["source_1"],data["source_2"]
        self.assertEqual("official_report",authority["firsthand_kind"])
        self.assertEqual("",study["firsthand_kind"])
        self.assertTrue(study["research_allowed"])
        self.assertEqual(["Marsh Authority"],[x["name"] for x in authority["identity_candidates"]])
        self.assertEqual(["A. Researcher"],[x["name"] for x in study["identity_candidates"]])
        self.assertNotIn("Ecology Journal",[x["name"] for x in study["identity_candidates"]])
        live={"sources":{k:model_fixture_row(row(v,k=="source_2"),v) for k,v in data.items()}}
        self.assertNotIn("origin",live["sources"]["source_1"]["evidence"])
        self.assertNotIn("actor",live["sources"]["source_2"]["evidence"])
        contract=schema(data)
        self.assertTrue(_matches_model_schema(live,contract,contract["$defs"]))
        out,why=p.evaluate_model(live)
        self.assertEqual(["official_report","primary_research"],[x["kind"] for x in out],why)
        for field,value in [("identity_id","a99999"),("identity_id",study["identity_candidates"][0]["id"]),("origin","Invented organisation")]:
            bad=copy.deepcopy(live);bad["sources"]["source_1"]["evidence"][field]=value
            self.assertFalse(_matches_model_schema(bad,contract,contract["$defs"]))
            out,why=p.evaluate_model(bad);self.assertEqual(1,len(out),why)
            self.assertEqual(1,why["invalid_case_model_contract"])
        bad=copy.deepcopy(live)
        bad["sources"]["source_2"].update(decision="firsthand",kind="official_report")
        self.assertFalse(_matches_model_schema(bad,contract,contract["$defs"]))
        self.assertEqual(1,p.evaluate_model(bad)[1]["invalid_case_model_contract"])

    def test_research_author_candidates_prefer_article_metadata_and_deduplicate(self):
        d=original(1,research=True)
        d["document_metadata"].update(citation_author=["Researcher, A.","A. Researcher","Other Researcher"],author=["Generic website author"],**{"dc.creator":["Unrelated page creator"]})
        p=CaseReviewPacket([d],"wetlands");data,_=p.model_view()
        self.assertEqual(["Researcher, A.","Other Researcher"],[x["name"] for x in data["source_1"]["identity_candidates"]])

    def test_metadata_identity_does_not_prove_body_action_and_unverified_publisher_not_offered(self):
        d=original(1)
        p=CaseReviewPacket([d],"wetlands");data,_=p.model_view()
        good=model_fixture_row(row(data["source_1"]),data["source_1"])
        bad=copy.deepcopy(good)
        bad["evidence"]["action"]="will undertake a future project"
        self.assertFalse(p.evaluate_model({"sources":{"source_1":bad}})[0])
        d["publisher_identity"]=make_record("Other Organization","publisher","citation_publisher")
        q=CaseReviewPacket([d],"wetlands");data,_=q.model_view()
        self.assertEqual([],data["source_1"]["identity_candidates"])
        self.assertFalse(_matches_model_schema({"sources":{"source_1":good}},schema(data),schema(data)["$defs"]))

    def test_supported_reporting_transition_and_secondary_attribution_kept(self):
        d=original(1)
        d["kind"]="editorial_report"
        p=CaseReviewPacket([d],"wetlands");data,_=p.model_view()
        self.assertEqual("firsthand_reporting",data["source_1"]["firsthand_kind"])
        fixture=row(data["source_1"]);fixture["kind"]="firsthand_reporting"
        out,why=p.evaluate_model({"sources":{"source_1":model_fixture_row(fixture,data["source_1"])}})
        self.assertEqual(1,len(out),why);self.assertEqual("firsthand_reporting",out[0]["kind"])
        # Secondary origin must be explicitly in the selected attribution passage;
        # it is not auto-populated with the source publisher.
        secondary=row(data["source_1"]);secondary.update(role="secondary",kind="editorial_report")
        out,why=p.evaluate_model({"sources":{"source_1":model_fixture_row(secondary,data["source_1"])}})
        self.assertEqual(1,len(out),why);self.assertEqual("secondary",out[0]["case_evidence"]["role"])
        bad=copy.deepcopy(secondary);bad["origin"]="Unverified institution"
        self.assertFalse(p.evaluate_model({"sources":{"source_1":model_fixture_row(bad,data["source_1"])}})[0])

    def test_exact_new_cache_routes_and_secrets(self):
        valid=[
            "https://www.nie.re.kr/nie/bbs/BMSR00029/view.do?boardId=695966857&menuNo=200098",
            "https://www.kci.go.kr/kciportal/landing/article.kci?arti_id=ART003143704",
            "https://www.kci.go.kr/kciportal/ci/sereArticleSearch/ciSereArtiView.kci?sereArticleSearchBean.artiId=ART003143704",
            "https://www.thebk.co.kr/news/articleView.html?idxno=307105"]
        for url in valid:self.assertEqual((url,"public_selector"),normalize_cache_url(url))
        for url in [valid[0].split("&")[0],valid[1].split("?")[0],valid[3]+"&session=secret",valid[3]+"&idxno=12",
                    "https://www.thebk.co.kr/other?idxno=307105","https://www.mcee.go.kr/hg/web/board/read.do%3Bjsessionid%3DTEST?boardId=123"]:
            self.assertFalse(normalize_cache_url(url)[0],url)

if __name__=="__main__":unittest.main()
