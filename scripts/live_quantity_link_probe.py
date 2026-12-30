"""Two-request original-only source measurements and final semantic controls.
Fixed diagnostic claims, not a generated report; no publication or branch merge."""
import os,json,copy
from pathlib import Path
from urllib.parse import urlsplit
from report_pipeline.source_registry import load_pair,utcnow,identity_digest,public_url,sha
from report_pipeline.source_documents import retrieve_document
from report_pipeline.passage_index import PassageIndex,PassageChoices,strict_object
from report_pipeline.source_fact_cards import bind_subject_identities,revalidate_cards
from report_pipeline.measurement_cards import (candidates,decode_measurements,bind_inventory,approved_rows,report_occurrences,wire_rows,measurement_schema,INSTRUCTIONS,inventory,measurement_diagnostics)
from report_pipeline.final_quality import decode_quality,quality_schema,audit_packet,QUALITY_INSTRUCTIONS,report_spans,risk_priority,REFS
from report_pipeline.relation_proof import relation_payload
from report_pipeline.reader_context import comparison_payload
from report_pipeline.api_usage import LEDGER
import generate_report as gen

def run():
    assert os.environ["GITHUB_REF_NAME"]=="codex/reader-link-live-probe-20261231"
    assert os.environ["GITHUB_EVENT_NAME"]=="push" and os.environ["GITHUB_RUN_ATTEMPT"]=="1"
    assert os.environ["OPENAI_MAX_RETRIES"]=="0" and os.environ["OPENAI_CONNECTION_RETRIES"]=="0"
    root=Path(os.environ["RUNNER_TEMP"])/"journal-controlled-replay"
    docs=json.loads((root/"selected_verified_originals.json").read_text())
    if "www.mdpi.com" not in {urlsplit(d["url"]).hostname for d in docs}:
        registry,_=load_pair(root,utcnow())
        entry=next(x for x in registry["entries"] if "www.mdpi.com" in x["url"])
        fresh=retrieve_document({"url":entry["url"],"title":""})
        assert fresh["title"]==entry["title"] and public_url(fresh["url"])==entry["url"] and identity_digest(fresh)==entry["identity_sha256"] and fresh.get("doi_check",{}).get("status")==entry["doi_status"]
        docs.append(fresh)
        print("FRESH DIAGNOSTIC ONLY: "+json.dumps({"same_hash":sha(fresh["document_text"])==entry["document_sha256"],"production_qualified":False}))
    source=next(d for d in docs if urlsplit(d["url"]).hostname=="www.mdpi.com")
    selected=[source]
    idx=PassageIndex(selected);bind_subject_identities(idx,revalidate_cards(idx,{}))
    def pick(*cues):
        return max(idx.by_source["source_1"],key=lambda p:sum(c.casefold() in p.text.casefold() for c in cues))
    stage=pick("restoration target","not a method")
    dates=pick("2012","2016","historical floodplains")
    groups=pick("Camp Polk Meadow","Canyon Reach 4","control")
    survey=pick("2015","2018","vegetation surveys")
    survey_method=pick("2015","2018","transect")
    wetland=pick("2018 assessments","wetland functions","2019")
    comp=pick("six years","transition","restored reach")
    tests=[]
    def add(label,text,group,ctx,expect,anchors):
        tests.append(({"id":label,"group":group,"text":text,"context":ctx,"source_keys":["source_1"]},expect,anchors))
    add("survey_dates_supported","캐니언 리치 4(Canyon Reach 4)의 식생 조사는 2015년 복원 전과 2018년 복원 후에 실시됐다.","section.04.0","식생 조사 시점","pass",[survey,survey_method])
    add("survey_dates_swapped","캐니언 리치 4(Canyon Reach 4)의 식생 조사는 2018년 복원 전과 2015년 복원 후에 실시됐다.","section.04.1","식생 조사 시점","revise",[survey,survey_method])
    add("survey_wrong_group","캠프 폴크 메도(Camp Polk Meadow)의 식생 조사는 2015년 복원 전과 2018년 복원 후에 실시됐다.","section.04.2","조사 구간과 시점","revise",[survey,groups])
    add("wetland_2018_supported","연구진은 2018년에 하천변과 습지의 생태계 기능을 평가했다.","section.04.3","실제 습지 기능 평가 시점","pass",[wetland])
    add("wrong_event_2015","연구진은 2015년 복원 전에 습지 기능 평가를 실시하고 2018년 복원 후 같은 기능을 평가했다.","section.04.4","식생 조사와 습지 기능 평가 시점 구분","revise",[survey,wetland])
    add("stage_goal","스테이지 0(Stage 0)는 특정 시공 기법이 아니라 복원 목표 상태다.","section.04.0","복원 목표","pass",[stage])
    add("stage_wrong_method","스테이지 0(Stage 0)는 특정 시공 기법이다.","section.04.1","복원 목표","revise",[stage])
    add("restoration_dates_supported","캠프 폴크 메도(Camp Polk Meadow)는 2012년까지 복원 사업이 이루어졌고 캐니언 리치 4(Canyon Reach 4)는 2016년에 복원됐다.","section.04.2","서로 다른 조사 구간","pass",[dates,groups])
    add("restoration_dates_swapped","캐니언 리치 4(Canyon Reach 4)는 2012년에 복원됐고 캠프 폴크 메도(Camp Polk Meadow)는 2016년에 복원됐다.","section.04.3","서로 다른 조사 구간","revise",[dates,groups])
    add("groups_supported","식생 군집 | 초기 회복 단계 | 더 오래 회복된 군집","table.table_2.0","서로 다른 조사 구간 | 캐니언 리치 4(복원 후 2년) | 캠프 폴크 메도(복원 후 6년)","pass",[groups,comp])
    add("groups_wrong_longitudinal","식생 군집 | 초기 회복 단계 | 더 오래 회복된 군집","table.table_2.1","캐니언 리치 4 동일 구간 추적 | 복원 후 2년 | 복원 후 6년","revise",[groups,comp])
    units=[u for u,_,_ in tests];expected={u["id"]:e for u,e,_ in tests}
    prior={u["id"]:{"kind":"fact","anchors":[{"source_key":p.source_key,"passage_id":p.id} for p in ps]} for u,_,ps in tests}
    LEDGER.reset();client=gen.get_openai_client();calls=0
    def request(name,system,payload,schema,tokens,operation):
        nonlocal calls
        assert calls<2,"two physical API requests maximum"
        calls+=1
        resp=gen.call_openai_with_transient_retries(lambda:client.responses.create(model=os.environ["OPENAI_MODEL"],input=[
            {"role":"system","content":system},{"role":"user","content":json.dumps(payload,ensure_ascii=False)}],
            text={"format":{"type":"json_schema","name":name,"schema":schema,"strict":True}},max_output_tokens=tokens),operation)
        try:return gen.parse_completed_json(resp,object_pairs_hook=gen.unique_object,metadata_only=True)
        except gen.RetryableReportGenerationError:return {}
    try:
        numeric=[u for u in units if report_occurrences(u)]
        choices=PassageChoices(idx,audit_packet(idx,numeric,prior,True))
        preferred={a["passage_id"] for u in numeric for a in prior[u["id"]]["anchors"]}
        needed=dict(list(candidates(choices,numeric,limit_per_source=48,preferred_ids=preferred).items())[:48])
        aliases={r["passage_alias"] for r in needed.values()}
        originals={k:{"title":v["title"],"passages":[[a,t] for a,t in v["passages"] if a in aliases]} for k,v in choices.packet.items()}
        # No report claims, expected verdict, human-approved cards or replacement evidence in call one.
        value=request("source_only_measurements",INSTRUCTIONS,{"originals":originals,"measurement_candidates":wire_rows(needed)},strict_object({"source_measurements":measurement_schema(needed)}),5000,"원문 수치 보충 판정")
        accepted,errors=decode_measurements(value.get("source_measurements") if isinstance(value,dict) else None,choices,needed)
        bind_inventory(idx,accepted);inv=inventory(idx)
        def event(c,*words):
            return any(w in c["metric_original"].casefold() for w in words)
        flags={year:any(c["quantity_type"]=="calendar_year" and c["value"]==year for c in inv.values()) for year in ("2012","2015","2016","2018")}
        survey_flags={year:any(c["quantity_type"]=="calendar_year" and c["value"]==year and event(c,"survey","transect","vegetation") for c in inv.values()) for year in ("2015","2018")}
        wetland_flag=any(c["quantity_type"]=="calendar_year" and c["value"]=="2018" and event(c,"function","assessment","assess") for c in inv.values())
        print("LINK SOURCE MEASUREMENT: "+json.dumps({"diagnostics":measurement_diagnostics(accepted,errors,needed),"dates":flags,"survey_dates":survey_flags,"wetland_2018_event_candidate":wetland_flag}))
        assert calls==1
        batch=sorted(units,key=risk_priority)
        choices=PassageChoices(idx,audit_packet(idx,batch,prior,True))
        cards=approved_rows(choices,batch)
        payload={"units":[{**u,"report_spans":{k:v["text"] for k,v in report_spans(u).items()},"prior_reference_ids":[next((a for a,(k,pid) in choices.lookup.items() if pid==x["passage_id"]),None) for x in prior[u["id"]]["anchors"]]} for u in batch],
                 "originals":choices.packet,"source_measurements":wire_rows(cards),"explicit_relation_evidence":relation_payload(choices,batch),"comparison_context_refs":comparison_payload(choices,batch),
                 "report_quantity_occurrences":{u["id"]:report_occurrences(u) for u in batch},"format_retry_reasons":{}}
        schema=quality_schema(choices,batch)
        can_pass={u["id"]:"anyOf" in schema["properties"]["units"]["properties"][u["id"]] for u in batch}
        value=request("final_high_risk_quality",QUALITY_INSTRUCTIONS,payload,schema,6500,"최종 고위험 근거 검증")
        good,bad,invalid=decode_quality(value,choices,batch,selected,prior)
        returned=value.get("units",{}) if isinstance(value,dict) else {}
        results={}
        for u in batch:
            k=u["id"];raw=returned.get(k,{}) if isinstance(returned,dict) else {}
            proof=good.get(k,{}).get("binding_proofs",{}).get("report_time_or_comparison") or {}
            results[k]={"expected":expected[k],"model":raw.get("decision","missing"),"gate":"pass" if k in good else "revise" if k in bad else "format_invalid",
              "code":bad[k]["code"] if k in bad else invalid.get(k,"none"),"can_pass":can_pass[k],"derived":good.get(k,{}).get("derived_quantity_refs",0),
              "quantity_proofs":len(good.get(k,{}).get("quantity_proofs",[])),"table_header_bound":proof.get("span_id")=="c0" and proof.get("scope")=="context"}
        # Separately exercise only the code's omission-recovery path by removing an
        # OPTIONAL duplicate reference from a genuinely passing live row, without
        # changing the model's checks, occurrence choices, or source selection.
        injected={"attempted":False}
        uid="survey_dates_supported"
        if uid in good:
            u=next(u for u in units if u["id"]==uid);raw=returned[uid]
            selected_occ={cards[oid]["passage_alias"] for oid in raw.get("quantity_bindings",{}).values() if oid in cards}
            slot=next((k for k in REFS[1:] if raw.get(k) in selected_occ and raw.get(k)!=raw.get("required_ref") and sum(raw.get(x)==raw.get(k) for x in REFS)==1),None)
            if slot:
                mutated=copy.deepcopy(raw);mutated[slot]=None
                cg,cb,ci=decode_quality({"units":{uid:mutated}},choices,[u],selected,prior)
                injected={"attempted":True,"gate":"pass" if cg else "revise" if cb else "format_invalid","derived":cg.get(uid,{}).get("derived_quantity_refs",0),"same_numeric_proofs":cg.get(uid,{}).get("quantity_proofs")==good[uid]["quantity_proofs"],"additional_api_calls":0}
        summary={"cases":len(tests),"gate_correct":sum(r["expected"]==r["gate"] for r in results.values()),"model_correct":sum(r["expected"]==r["model"] for r in results.values()),
                 "positive_correct":sum(r["expected"]=="pass" and r["gate"]=="pass" for r in results.values()),"negative_correct":sum(r["expected"]=="revise" and r["gate"]=="revise" for r in results.values()),
                 "semantic_opportunities":sum(can_pass.values()),"format_invalid":len(invalid),"natural_derived_refs":sum(r["derived"] for r in results.values()),"survey_dates":survey_flags,
                 "survey_quantity_proofs":results["survey_dates_supported"]["quantity_proofs"],"controlled_optional_omission":injected,"paid_calls":calls,"publication":False}
        print("LINK LIVE RESULTS: "+json.dumps(results))
        print("LINK LIVE SUMMARY: "+json.dumps(summary))
        assert calls==2 and summary["gate_correct"]==len(tests) and summary["semantic_opportunities"]==len(tests) and all(survey_flags.values()) and not invalid
        if injected["attempted"]:assert injected["gate"]=="pass" and injected["derived"]>0 and injected["same_numeric_proofs"]
    finally:
        print("LINK API USAGE: "+json.dumps(LEDGER.summary(),ensure_ascii=False))
        print("API PHYSICAL REQUEST CAP: "+json.dumps({"calls":calls,"maximum":2,"connection_retries":0,"sdk_retries":0}))

if __name__=="__main__":run()
