"""Four-physical-call, private-only reader context probe. Synthetic draft fixtures
exercise the real repair path and original-source final quality verifier.
Never publishes a report or alters original source/cache qualification."""
import json,copy,os,re
from pathlib import Path
from urllib.parse import urlsplit
from report_pipeline.source_registry import load_pair,utcnow,identity_digest,public_url,sha
from report_pipeline.source_documents import retrieve_document
from report_pipeline.passage_index import PassageIndex,PassageChoices,strict_object,UnsupportedEvidenceError
from report_pipeline.claim_evidence import collect_units
from report_pipeline.source_fact_cards import bind_subject_identities,revalidate_cards
from report_pipeline.measurement_cards import (candidates,decode_measurements,bind_inventory,approved_rows,report_occurrences,wire_rows,measurement_schema,INSTRUCTIONS,inventory,measurement_diagnostics)
from report_pipeline.final_quality import decode_quality,quality_schema,audit_packet,QUALITY_INSTRUCTIONS,report_spans,risk_priority
from report_pipeline.relation_proof import relation_payload
from report_pipeline.reader_context import comparison_payload,reader_diagnostics
from report_pipeline.editorial_quality import editorial_issues,remove_wire_range_citations
from report_pipeline.local_repair import repair_slots
from report_pipeline.api_usage import LEDGER
import generate_report as gen

def sample(docs):
    # Purpose-built reproduction, not the previous private report.
    p="하천과 범람원 사이 물의 흐름이 다시 연결되면 하천변의 물리적 구조와 식생이 변화한다. 이러한 변화는 수변 생물이 서식할 수 있는 환경의 형성과 관련된다."
    return {"title":"습지 복원 대표 사례 비교 시험","sections":[
         {"id":"03-2","title":"하천과 범람원의 연결","source_keys":["source_1"],"body":[p,p+" 습지의 구조와 기능 변화는 중요한 의미가 있다(p1~p12)."]},
         {"id":"04","title":"와이추즈 크리크의 복원 사례","source_keys":["source_1"],"body":["미국 오리건주의 와이추즈 크리크(Whychus Creek)에서는 스테이지 0(Stage 0) 복원 프로젝트가 수행됐다. 연구진은 복원 성과를 비교했다."]}],
        "term_box":{"title":"핵심 용어","items":[{"term":"스테이지 0(Stage 0)","description":"스테이지 0는 하천과 범람원을 연결하는 특정 시공 기법이다."}]},
        "tables":[{"id":"table_2","title":"와이추즈 크리크 복원 후 시간별 변화","headers":["항목","복원 후 2년","복원 후 6년"],
              "rows":[["식생 군집","복원 초기의 회복","더 성숙한 군집"]],"caption":"복원 구간의 식생 비교","placement_hint":"04"}],
        "sources":[{k:d[k] for k in ("url","title","publisher")} for d in docs]}

def target_slots(report):
    fields=[
        ("section.03-2.1","reader_context_overlap","첫 문단의 설명을 되풀이하지 말고, 이 연구의 구체적인 원리 또는 근거를 새롭게 설명한다. 관측 결과와 그 의미를 연결하고 근거가 없는 수치는 생략."),
        ("section.04.0","reader_concept_intro","복원 목표인 스테이지 0이 무엇인지, 왜 필요한지 설명하고 실제 와이추즈 크리크의 비교 구간·복원 시점을 원문에 의해서만 연결한다. 목표와 방법을 구분한다."),
        ("term.0","reader_concept_intro","정확한 정의·목표 상태와 시공 기법의 차이를 원문에 근거해 설명."),
        ("table.table_2.title","comparison_header_context","동일한 장소의 6년 추적 결과가 아니라 서로 다른 실제 연구 구간 비교라는 점을 명확히 한다."),
        ("table.table_2.header.1","comparison_header_context","2016년에 복원한 2년 경과 조사 구간의 실제 이름과 관측 기간을 정확히 표시."),
        ("table.table_2.header.2","comparison_header_context","2009~2012년에 복원한 6년 경과 비교 구간의 실제 이름과 관측 기간을 정확히 표시.")]
    error=UnsupportedEvidenceError("context diagnostic",code=fields[0][1],field=fields[0][0])
    error.issues=[{"field":k,"code":c,"detail":d} for k,c,d in fields]
    slots=repair_slots(report,error)
    # This fixture's provenance is exactly the one source under test; restrict
    # all target fields to its independently read original.
    for slot in slots.values():slot["source_keys"]=["source_1"];slot["allow_route"]=False
    assert len(slots)==6
    return slots

def run():
    root=Path(os.environ["RUNNER_TEMP"])/"journal-controlled-replay"
    private=Path(os.environ["RUNNER_TEMP"])/"reader-context-private";private.mkdir(mode=0o700,exist_ok=True)
    assert os.environ["GITHUB_REF_NAME"]=="codex/reader-context-live-probe-20261231"
    assert os.environ["GITHUB_EVENT_NAME"]=="push" and os.environ["GITHUB_RUN_ATTEMPT"]=="1"
    assert os.environ["OPENAI_MAX_RETRIES"]=="0" and os.environ["OPENAI_CONNECTION_RETRIES"]=="0"
    docs=json.loads((root/"selected_verified_originals.json").read_text())
    if "www.mdpi.com" not in {urlsplit(d["url"]).hostname for d in docs}:
        registry,_=load_pair(root,utcnow())
        entry=next(x for x in registry["entries"] if "www.mdpi.com" in x["url"])
        fresh=retrieve_document({"url":entry["url"],"title":""})
        assert fresh["title"]==entry["title"] and public_url(fresh["url"])==entry["url"] and identity_digest(fresh)==entry["identity_sha256"] and fresh.get("doi_check",{}).get("status")==entry["doi_status"]
        docs.append(fresh)
        print("FRESH DIAGNOSTIC ONLY: "+json.dumps({"same_hash":sha(fresh["document_text"])==entry["document_sha256"],"production_qualified":False}))
    first=next(d for d in docs if urlsplit(d["url"]).hostname=="www.mdpi.com")
    docs=[first]+[d for d in docs if d is not first][:5]
    assert len(docs)==6
    idx=PassageIndex(docs);bind_subject_identities(idx,revalidate_cards(idx,{}))
    original=sample(docs)
    report=copy.deepcopy(original)
    removed=remove_wire_range_citations(report)
    assert removed==["section.03-2.1"]
    before=reader_diagnostics(report)
    slots=target_slots(report)
    LEDGER.reset()
    actual=gen.get_openai_client()
    calls=0
    class GuardResponses:
        def create(self,**kwargs):
            nonlocal calls
            assert calls<4,"four physical API calls maximum"
            calls+=1
            return actual.responses.create(**kwargs)
    class GuardClient:
        responses=GuardResponses()
    guard=GuardClient()
    gen.get_openai_client=lambda:guard
    result={"fixture":True,"before":original,"normalized_before":report,"after":None,"fixed_results":{},"revised_results":{},"published":False}
    def dump():
        result["paid_calls"]=calls;result["usage"]=LEDGER.summary()
        (private/"comparison.json").write_text(json.dumps(result,ensure_ascii=False),encoding="utf-8")
    def request(name,system,payload,schema,tokens,operation):
        resp=gen.call_openai_with_transient_retries(lambda:guard.responses.create(model=os.environ["OPENAI_MODEL"],input=[
            {"role":"system","content":system},{"role":"user","content":json.dumps(payload,ensure_ascii=False)}],
            text={"format":{"type":"json_schema","name":name,"schema":schema,"strict":True}},max_output_tokens=tokens),operation)
        try:return gen.parse_completed_json(resp,object_pairs_hook=gen.unique_object,metadata_only=True)
        except gen.RetryableReportGenerationError:return {}
    def pick(*cues):
        return max(idx.by_source["source_1"],key=lambda p:sum(c.casefold() in p.text.casefold() for c in cues))
    stage=pick("restoration target","not a method")
    dates=pick("2012","2016","historical floodplains")
    groups=pick("Camp Polk Meadow","Canyon Reach 4","control")
    metric=pick("2.5-fold","active riparian area")
    comp=pick("six years","transition","restored reach")
    tests=[]
    def add(label,text,group,ctx,expect,anchors):
        tests.append(({"id":label,"group":group,"text":text,"context":ctx,"source_keys":["source_1"]},expect,anchors))
    add("stage_goal","스테이지 0(Stage 0)는 특정 시공 기법이 아니라 복원 목표 상태다.","section.04.0","복원 목표","pass",[stage])
    add("stage_wrong_method","스테이지 0(Stage 0)는 특정 시공 기법이다.","section.04.0","복원 목표","revise",[stage])
    add("dates_correct","캠프 폴크 메도(Camp Polk Meadow)는 2012년까지 복원 사업이 이루어졌고 캐니언 리치 4(Canyon Reach 4)는 2016년에 복원됐다.","section.04.1","서로 다른 조사 구간","pass",[dates,groups])
    add("dates_swapped","캐니언 리치 4(Canyon Reach 4)는 2012년에 복원됐고 캠프 폴크 메도(Camp Polk Meadow)는 2016년에 복원됐다.","section.04.1","서로 다른 조사 구간","revise",[dates,groups])
    add("groups_correct","식생 군집 | 초기 회복 단계 | 더 오래 회복된 군집","table.table_2.0","서로 다른 조사 구간 | 캐니언 리치 4(복원 후 2년) | 캠프 폴크 메도(복원 후 6년)","pass",[groups,comp])
    add("groups_wrong_longitudinal","식생 군집 | 초기 회복 단계 | 더 오래 회복된 군집","table.table_2.0","캐니언 리치 4 동일 구간 추적 | 복원 후 2년 | 복원 후 6년","revise",[groups,comp])
    try:
        # Call 1: actual production slot-level writer repair, no broad regeneration.
        revised,pending=gen.repair_claim_batch_once(report,docs,slots)
        result["after"]=revised
        after=reader_diagnostics(revised)
        changed=[k for k,v in slots.items() if __import__("report_pipeline.local_repair",fromlist=["at"]).at(revised,v["path"])!=v["value"]]
        assert calls==1
        result["editorial"]={"changed":changed,"pending":list(pending),"before_overlap":len(before["candidate_duplicate_pairs"]),"after_overlap":len(after["candidate_duplicate_pairs"]),"before_intro":len(before["concept_intro_candidates"]),"after_intro":len(after["concept_intro_candidates"]),"visible_issues":editorial_issues(revised)}
        print("EDITORIAL DIAGNOSTIC: "+json.dumps({k:v for k,v in result["editorial"].items() if k!="visible_issues"}|{"visible_issues":len(result["editorial"]["visible_issues"])}))
        dump()
        changed_units=[{**u,"source_keys":["source_1"]} for u in collect_units(revised) if u["group"] in {"section.03-2.1","section.04.0","term.0","table.table_2.0"}]
        assert changed_units and len(changed_units)<=24
        cases=[u for u,_,_ in tests]
        prior={u["id"]:{"kind":"fact","anchors":[{"source_key":p.source_key,"passage_id":p.id} for p in ps]} for u,_,ps in tests}
        for u in changed_units:
            ps=[groups,comp] if u["group"].startswith("table.") else [stage,dates] if u["group"] in {"section.04.0","term.0"} else [metric,stage]
            prior[u["id"]]={"kind":"fact","anchors":[{"source_key":p.source_key,"passage_id":p.id} for p in ps]}
        # Call 2: source-only measurements. No report text or expected verdict reaches this model.
        all_units=cases+changed_units
        numeric=[u for u in all_units if report_occurrences(u)]
        choices=PassageChoices(idx,audit_packet(idx,numeric,prior,True))
        preferred={a["passage_id"] for u in numeric for a in prior[u["id"]]["anchors"]}
        needed=dict(list(candidates(choices,numeric,limit_per_source=48,preferred_ids=preferred).items())[:48])
        aliases={r["passage_alias"] for r in needed.values()}
        originals={k:{"title":v["title"],"passages":[[a,t] for a,t in v["passages"] if a in aliases]} for k,v in choices.packet.items()}
        value=request("source_only_measurements",INSTRUCTIONS,{"originals":originals,"measurement_candidates":wire_rows(needed)},strict_object({"source_measurements":measurement_schema(needed)}),5000,"원문 수치 보충 판정")
        accepted,errors=decode_measurements(value.get("source_measurements") if isinstance(value,dict) else None,choices,needed)
        bind_inventory(idx,accepted)
        inv=inventory(idx)
        targets={year:any(c["source_key"]=="source_1" and c["quantity_type"]=="calendar_year" and c["value"]==year for c in inv.values()) for year in ("2012","2016")}
        result["source_measurements"]={**measurement_diagnostics(accepted,errors,needed),"date_targets":targets}
        print("CONTEXT SOURCE MEASUREMENTS: "+json.dumps({"candidates":len(needed),"bound":len(inv),"dates":targets,"error_count":len(errors)}))
        def final(batch,expected):
            choices=PassageChoices(idx,audit_packet(idx,batch,prior,True))
            payload={"units":[{**u,"report_spans":{k:v["text"] for k,v in report_spans(u).items()},"prior_reference_ids":[next((a for a,(k,pid) in choices.lookup.items() if pid==x["passage_id"]),None) for x in prior[u["id"]]["anchors"]]} for u in batch],
                     "originals":choices.packet,"source_measurements":wire_rows(approved_rows(choices,batch)),
                     "explicit_relation_evidence":relation_payload(choices,batch),"comparison_context_refs":comparison_payload(choices,batch),
                     "report_quantity_occurrences":{u["id"]:report_occurrences(u) for u in batch},"format_retry_reasons":{}}
            schema=quality_schema(choices,batch)
            opportunities={u["id"]:"anyOf" in schema["properties"]["units"]["properties"][u["id"]] for u in batch}
            v=request("final_high_risk_quality",QUALITY_INSTRUCTIONS,payload,schema,min(10000,max(1800,360*len(batch)+800+80*sum(len(report_occurrences(u)) for u in batch))),"최종 고위험 근거 검증")
            good,bad,invalid=decode_quality(v,choices,batch,docs,prior);rows=v.get("units",{}) if isinstance(v,dict) else {}
            out={}
            for u in batch:
                k=u["id"];raw=rows.get(k,{}) if isinstance(rows,dict) else {}
                gate="pass" if k in good else "revise" if k in bad else "format_invalid"
                proof=good.get(k,{}).get("binding_proofs",{}).get("report_time_or_comparison") or {}
                out[k]={"expected":expected.get(k,"pass"),"model":raw.get("decision","missing"),"gate":gate,"code":bad[k]["code"] if k in bad else invalid.get(k,"none"),
                    "detail":bad.get(k,{}).get("detail",raw.get("detail","")),"can_pass":opportunities[k],
                    "context_header_bound":proof.get("span_id")=="c0" and proof.get("scope")=="context",
                    "quantity_proofs":len(good.get(k,{}).get("quantity_proofs",[])),
                    "relation_proofs":len(good.get(k,{}).get("relation_proofs",[]))}
            return out
        # Calls 3, 4: fixed positive/negative controls and all changed claims separately.
        result["fixed_results"]=final(cases,{u["id"]:e for u,e,_ in tests});dump()
        result["revised_results"]=final(changed_units,{})
        fixed=result["fixed_results"];edited=result["revised_results"]
        summary={"fixed_total":len(fixed),"fixed_gate_correct":sum(x["gate"]==x["expected"] for x in fixed.values()),"fixed_model_correct":sum(x["model"]==x["expected"] for x in fixed.values()),
                 "fixed_semantic_opportunities":sum(x["can_pass"] for x in fixed.values()),
                 "revised_total":len(edited),"revised_pass":sum(x["gate"]=="pass" for x in edited.values()),
                 "context_header_correct_bound":fixed["groups_correct"]["context_header_bound"],
                 "revised_header_bound":any(x["context_header_bound"] for x in edited.values()),
                 "format_invalid":sum(x["gate"]=="format_invalid" for x in [*fixed.values(),*edited.values()]),
                 "changed_slots":len(changed),"pending_slots":len(pending),"overlap_before":len(before["candidate_duplicate_pairs"]),"overlap_after":len(after["candidate_duplicate_pairs"]),"intro_before":len(before["concept_intro_candidates"]),"intro_after":len(after["concept_intro_candidates"]),"paid_calls":calls,"publication":False}
        result["summary"]=summary
        print("CONTEXT LIVE SUMMARY: "+json.dumps(summary))
        print("CONTEXT LIVE FIXED: "+json.dumps({k:{a:v for a,v in x.items() if a!="detail"} for k,x in fixed.items()}))
        print("CONTEXT LIVE REVISED: "+json.dumps({k:{a:v for a,v in x.items() if a!="detail"} for k,x in edited.items()}))
        assert calls==4
        assert summary["fixed_gate_correct"]==len(fixed) and summary["fixed_semantic_opportunities"]==len(fixed) and summary["revised_pass"]==len(edited) and summary["context_header_correct_bound"] and summary["revised_header_bound"] and not summary["format_invalid"]
    finally:
        dump()
        print("CONTEXT API USAGE: "+json.dumps(LEDGER.summary(),ensure_ascii=False))
        print("API PHYSICAL REQUEST CAP: "+json.dumps({"calls":calls,"maximum":4,"connection_retries":0,"sdk_retries":0}))

if __name__=="__main__":
    run()
