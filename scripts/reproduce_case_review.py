"""No-model replay of previous public originals using specific-case proof fixtures.
Human-specified regression verdicts are inputs (not real LLM classification).
"""
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
import json,re
from report_pipeline.source_documents import retrieve_document, EvidenceError
from report_pipeline.source_registry import reuse_entry
from report_pipeline.case_reassessment import CaseReviewPacket, new_budget, pick_documents, ANCHORS, LITERALS
from report_pipeline.case_evidence import has_case
from report_pipeline.cache_url import normalize_cache_url

ROOT=Path(__file__).resolve().parents[1]
FIXTURE=ROOT/"tests/fixtures/qualified_case_candidates_20261229.json"
TOPIC="습지 생태계의 구조와 기능: 인류와 자연이 공존하는 지속가능한 공간"
def reread(r):
    try:
        fresh=retrieve_document({"url":r["url"],"title":""})
        matched=reuse_entry(r,fresh)
        return r,matched,"exact_revalidated" if matched else "identity_or_original_changed"
    except Exception as exc:
        return r,None,str(exc) if isinstance(exc,EvidenceError) else type(exc).__name__

def fixture_row(p):
    def find(pattern,exclude=""):
        for pid,t in p["passages"]:
            m=re.search(pattern,t,re.I)
            if m and pid!=exclude:return pid,m.group()
        return "",""
    title=p["title"]
    if "Whychus Creek" in title:
        name="Whychus Creek";kind="primary_research"
        origin=next((x["name"] for x in p.get("identity_candidates",[]) if x["type"]=="author" and "krivtsov" in x["name"].casefold()),
                    next((v for vals in p.get("authors",{}).values() for v in vals if "krivtsov" in v.casefold()),"Vladimir Krivtsov"))
        ca,target=find(r"Whychus Creek")
        pid,period=find(r"2012 and 2016|August 2018|2018|2016")
        org,_=find(r"(?:we|our study|this study)\s+(?:conducted|collected|observed|established|recorded|measured|used)")
        action_id,action=find(r"combined pre- and post-restoration vegetation surveys|resurveyed the reach|conducted detailed floristic observations|established focal plant community study areas|recorded all plant species observed|collected data|applied comparative statistical analyses|carried out|field campaign")
        det,outcome=find(r"species richness and structural diversity increased significantly|increased significantly|improved markedly|recorded all plant species observed|were recorded|observed differences|results documented|were observed|were detected|were found")
        met,_=find(r"transects|quadrats|sampling|field campaign",det)
        res,_=find(r"were recorded|results|recorded all plant species observed",met)
        if not org:org=action_id
        actor_id,_=find(re.escape(origin))
        actor_id=actor_id or action_id
    elif "Prime Hook" in title:
        name="Prime Hook National Wildlife Refuge";kind=p["prior_kind"];origin=p["publisher"]
        ca,target=find(r"Prime Hook National Wildlife Refuge")
        pid,period=find(r"2016")
        action_id,action=find(r"completed in 2016|restoration repaired breached marshes")
        org,_=find(r"completed in 2016|restoration repaired|restoration effort")
        det,outcome=find(r"created additional habitat|tidal marsh were restored|completed in 2016")
        actor_id,_=find(r"U\.S\. Fish (?:&|and) Wildlife Service");actor_id=actor_id or action_id
        met=res=""
    elif "Kissimmee" in title:
        name="Kissimmee River";kind=p["prior_kind"];origin=p["publisher"]
        ca,target=find(r"Kissimmee River")
        pid,period=find(r"July 2021|2021|1999")
        action_id,action=find(r"construction for the Kissimmee River Restoration Project began|continuous water flow has been re-established|re-established to 24 miles")
        org,_=find(r"partnership|worked together|South Florida Water Management District")
        det,outcome=find(r"continuous water flow has been re-established|seasonal rains and flows now inundate")
        actor_id,_=find(r"South Florida Water Management District");actor_id=actor_id or action_id
        met=res=""
    else:return context_row(p)
    checks={"case":ca,"origin":org,"detail":det,"time":pid,"actor":actor_id,"action":action_id,"target_literal":target,"period_literal":period,"action_literal":action,"outcome_literal":outcome}
    if kind=="primary_research":checks.update(method=met,result=res)
    if not all(checks.values()):
        print("Human fixture missing fields: "+json.dumps({"title":title,"missing":[k for k,v in checks.items() if not v]},ensure_ascii=False))
        return None
    return dict(kind=kind,role="firsthand",name=name,origin=origin,reason="case_confirmed",scope="specific_actual",
        time_basis="period",action_status="completed",actor=origin,target=target,period=period,action=action,outcome=outcome,
        case_id=ca,origin_id=org,detail_id=det,actor_id=actor_id,target_id=ca,period_id=pid,action_id=action_id,methods_id=met,results_id=res)

def context_row(p):
    return {"kind":p["prior_kind"],"role":"context","name":"","origin":"","reason":"insufficient_case",
        "scope":"insufficient_case","time_basis":"","action_status":"",**{k:"" for k in LITERALS},**{k:"" for k in ANCHORS}}

def model_fixture_row(row, packet):
    """Convert a human-authored fixture, never repair an actual model response."""
    if row["role"]=="context":
        if row["reason"]=="primary_study_confirmed":
            return dict(decision="research_context",scope=row["scope"],methods_id=row["methods_id"],results_id=row["results_id"])
        return dict(decision="context",scope=row["scope"],reason=row["reason"])
    from report_pipeline.case_reassessment import MODEL_CASE_FIELDS
    from report_pipeline.document_identity import org_key
    evidence={k:row[k] for k in MODEL_CASE_FIELDS}
    if row["role"]=="firsthand":
        candidate=next((x for x in packet["identity_candidates"] if org_key(x["name"])==org_key(row["actor"])==org_key(row["origin"])),None)
        assert candidate, "Missing verified fixture identity"
        evidence.pop("actor");evidence.pop("origin");evidence["identity_id"]=candidate["id"]
    result={"evidence":evidence}
    if row["kind"]=="primary_research":
        result.update(decision="research_firsthand",methods_id=row["methods_id"],results_id=row["results_id"])
    elif row["role"]=="firsthand":
        result.update(decision="firsthand")
    else:result.update(decision="secondary")
    return result

def adversarial_overview(p):
    # Deliberate false-positive regression: recreate the previous generic name,
    # mark it as specific and populate IDs with actual passages. Must reject.
    pid=p["passages"][0][0]
    return dict(kind=p["prior_kind"],role="firsthand",name="습지연구",origin="국립생태원",reason="case_confirmed",
        scope="specific_actual",time_basis="period",action_status="completed",actor="국립생태원",target="내륙습지",
        period="2026",action="조사",outcome="관리",**{k:pid if k not in {"methods_id","results_id"} else "" for k in ANCHORS})

if __name__=="__main__":
    rows=json.loads(FIXTURE.read_text())["entries"]
    with ThreadPoolExecutor(max_workers=4) as pool:results=list(pool.map(reread,rows))
    docs=[]
    for r,d,why in results:
        print("Prior cache original re-read: "+json.dumps({"url":r["url"],"status":why},ensure_ascii=False))
        if d:docs.append(d)
    p=CaseReviewPacket(pick_documents(docs,new_budget()),TOPIC)
    verdict={};missing=[]
    for k,item in p.packet.items():
        result=fixture_row(item)
        if result is None:missing.append(item["title"]);result=context_row(item)
        verdict[k]=result
    raw_changes,raw_reasons=p.evaluate({"sources":verdict})
    model_packet,lookup=p.model_view()
    live={k:model_fixture_row(fixture_row(item) or context_row(item),item) for k,item in model_packet.items()}
    from report_pipeline.case_reassessment import schema, _matches_model_schema
    contract=schema(model_packet)
    for key,fixture in live.items():
        shape=contract["properties"]["sources"]["properties"][key]
        if not _matches_model_schema(fixture,shape,contract["$defs"]):
            # Only IDs, type/candidate counts and field names in public CI logs.
            item=model_packet[key]
            ids={k:v for k,v in fixture.get("evidence",{}).items() if k.endswith("_id")}
            print("Model fixture contract invalid: "+json.dumps({"title":item["title"],"decision":fixture.get("decision"),
                "selected_ids":ids,"identity_ids":[x["id"] for x in item["identity_candidates"]],
                "field_groups":{k:v for k,v in item["passage_groups"].items() if k in {"identity_actor","research_origin","executed","observed","origin"}}},ensure_ascii=False))
    assert _matches_model_schema({"sources":live},contract,contract["$defs"]), "Human fixture violates the actual model-facing contract"
    changes,reasons=p.evaluate_model({"sources":live})
    from report_pipeline.case_reassessment import proof_valid
    assert [d["case_evidence"] for d in raw_changes]==[d["case_evidence"] for d in changes], "Alias roundtrip changed case identity"
    assert [d["case_review_proof"]["anchors"] for d in raw_changes]==[d["case_review_proof"]["anchors"] for d in changes], "Alias roundtrip changed original passage"
    assert all(proof_valid(d["case_review_proof"],d["kind"],d["case_evidence"],d["document_text"],require_specific=True,publisher_identity=d["publisher_identity"],metadata=d.get("document_metadata",{})) for d in changes)
    print("Model contract original proof roundtrip: "+json.dumps({"cases":len(changes),"all_anchors_equal":True,"all_proofs_valid":True,"compact_ids":sum(len(m) for m in lookup.values()),"prior_packet_chars":len(json.dumps(p.packet,ensure_ascii=False,separators=(",",":"))),"compact_packet_chars":len(json.dumps(model_packet,ensure_ascii=False,separators=(",",":"))),"contract_chars":len(json.dumps(contract,ensure_ascii=False,separators=(",",":")))},ensure_ascii=False))
    print("Specific case packet reproduction: "+json.dumps({"previous_candidates":len(results),"exact_revalidated":len(docs),
        "review_candidates":len(p.packet),"passage_chars":p.chars,"missing_required_signals":missing,"fixture_decisions":reasons,
        "fixture_upgrades":[{"url":d["url"],"kind":d["kind"],"case":d["case_evidence"]} for d in changes],
        "note":"Human-specified regression verdicts on actual reread originals; no model call."},ensure_ascii=False))
    negative=next((d for d in docs if d["url"].endswith("menuNo=200248")),None)
    neg_rejected=False
    if negative:
        q=CaseReviewPacket([negative],TOPIC)
        if q.packet:
            neg,why=q.evaluate({"sources":{"source_1":adversarial_overview(q.packet["source_1"])}})
            qmodel,_=q.model_view()
            rawneg=model_fixture_row(adversarial_overview(qmodel["source_1"]),qmodel["source_1"])
            nmodel,mwhy=q.evaluate_model({"sources":{"source_1":rawneg}})
            context,cwhy=q.evaluate_model({"sources":{"source_1":{"decision":"context","scope":"general_program","reason":"insufficient_case"}}})
            neg_rejected=not neg and not nmodel and not context and cwhy=={"insufficient_case":1}
            print("Model contract negative case: "+json.dumps({"invalid_case_blocked":not nmodel,"decision":mwhy,"valid_context":cwhy},ensure_ascii=False))
            print("Actual generic programme negative fixture: "+json.dumps({"url":negative["url"],"rejected":neg_rejected,"reasons":why},ensure_ascii=False))
    # Same 3 original documents from the most recent live AI trial, including
    # the generic programme deliberately forced into the controlled packet.
    urls=["https://www.mdpi.com/2073-445X/15/3/500",
          "https://www.fws.gov/project/marsh-restoration-prime-hook-national-wildlife-refuge",
          "https://www.nie.re.kr/nie/main/contents.do?menuNo=200248"]
    known={d["url"]:d for d in docs}
    if all(url in known for url in urls):
        import copy
        exact=CaseReviewPacket([known[u] for u in urls],TOPIC)
        packet,_=exact.model_view()
        chosen={"sources":{k:model_fixture_row(fixture_row(x) or context_row(x),x) for k,x in packet.items()}}
        chosen["sources"]["source_3"]={"decision":"context","scope":"general_program","reason":"insufficient_case"}
        schema_exact=schema(packet)
        assert _matches_model_schema(chosen,schema_exact,schema_exact["$defs"])
        accepted,why=exact.evaluate_model(chosen)
        assert {d["url"] for d in accepted if d["case_evidence"]["role"]=="firsthand"}==set(urls[:2])
        assert why.get("insufficient_case")==1
        # Simulated wording mismatches on the actual unchanged originals;
        # the previous live response did not log its literal labels.
        variants=copy.deepcopy(chosen)
        variants["sources"]["source_1"]["evidence"].update(name="Whychus Creek habitat recovery study",target="Whychus Creek restoration area")
        variants["sources"]["source_2"]["evidence"].update(name="Prime Hook National Wildlife Refuge restoration initiative",target="Prime Hook marsh project")
        repaired,diagnostics=exact.evaluate_model(variants)
        assert {d["url"] for d in repaired if d["case_evidence"]["role"]=="firsthand"}==set(urls[:2]), diagnostics
        assert diagnostics.get("case_identity_label_normalized")==2
        assert [d["case_evidence"]["name"] for d in repaired]==["Whychus Creek","Prime Hook"]
        assert diagnostics.get("insufficient_case")==1
        bad=copy.deepcopy(variants)
        bad["sources"]["source_1"]["evidence"].update(name="Invented River habitat recovery",target="Invented River restoration")
        bad["sources"]["source_2"]["evidence"].update(period="1991 never occurred")
        rejected,rejected_diagnostics=exact.evaluate_model(bad)
        assert not rejected, rejected_diagnostics
        print("Controlled label tolerance fixture: "+json.dumps({"accepted":len(repaired),"case_names":[d["case_evidence"]["name"] for d in repaired],"diagnostics":diagnostics,"fabricated_identity_date_blocked":not rejected,"negative_diagnostics":rejected_diagnostics,"note":"Synthetic label variants, not the actual AI response; no API"},ensure_ascii=False))
        for label,edit in [
            ("unknown_id",lambda v:v["sources"]["source_1"]["evidence"].update(case_id="p999999")),
            ("cross_source_id",lambda v:v["sources"]["source_1"]["evidence"].update(case_id=v["sources"]["source_2"]["evidence"]["case_id"])),
            ("missing_id",lambda v:v["sources"]["source_2"]["evidence"].pop("target_id")),
            ("spurious_context_fields",lambda v:v["sources"]["source_3"].update(name="습지연구")),
            ("invented_identity",lambda v:v["sources"]["source_1"]["evidence"].update(identity_id="a999999")),
            ("cross_source_identity",lambda v:v["sources"]["source_1"]["evidence"].update(identity_id=v["sources"]["source_2"]["evidence"]["identity_id"])),
            ("free_origin_name",lambda v:v["sources"]["source_2"]["evidence"].update(origin="Unverified actor")),
            ("arbitrary_source_kind",lambda v:v["sources"]["source_1"].update(decision="firsthand",kind="official_report"))]:
            bad=copy.deepcopy(chosen);edit(bad)
            assert not _matches_model_schema(bad,schema_exact,schema_exact["$defs"])
            rejected,diag=exact.evaluate_model(bad)
            assert diag.get("invalid_case_model_contract")==1
            assert not any(d["url"]==urls[2] for d in rejected)
            print("Controlled AI contract negative fixture: "+json.dumps({"test":label,"blocked":True,"decisions":diag},ensure_ascii=False))
        assert accepted[0]["kind"]=="primary_research" and accepted[1]["kind"]=="official_report"
        print("Verified identity routing: "+json.dumps({key:{"prior_kind":x["prior_kind"],"firsthand_kind":x["firsthand_kind"],
            "research_allowed":x["research_allowed"],"identity_types":[y["type"] for y in x["identity_candidates"]],"identity_names":[y["name"] for y in x["identity_candidates"]]} for key,x in packet.items()},ensure_ascii=False))
        print("Controlled AI contract exact-source result: "+json.dumps({"sources":3,"firsthand":2,"context":1,"note":"Human-supplied classifications, no model API",
            "raw_packet_chars":len(json.dumps(exact.packet,ensure_ascii=False,separators=(",",":"))),
            "compact_packet_chars":len(json.dumps(packet,ensure_ascii=False,separators=(",",":"))),
            "schema_chars":len(json.dumps(schema_exact,ensure_ascii=False,separators=(",",":")))},ensure_ascii=False))
    else:
        print("Controlled original set not exactly revalidated; no matched comparison.")
        raise SystemExit(1)
    if not has_case(changes) or not neg_rejected:
        print("Replay incomplete or failed: no claim of semantic-model success.")
        raise SystemExit(1)
