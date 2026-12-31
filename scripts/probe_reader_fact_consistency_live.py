"""Isolated, synthetic probes reconstructed from the reviewed errors.
Uses exact revalidated original documents and production structured response
decoders. No publication, generation, source search, or production writes.
Four actual Responses calls maximum; all generated details are private."""
import copy,json,os
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from urllib.parse import urlsplit
import generate_report as gen
from report_pipeline.api_usage import LEDGER
from report_pipeline.claim_evidence import collect_units
from report_pipeline.claim_context import scope_payload
from report_pipeline.source_fact_cards import bind_subject_identities,revalidate_cards
from report_pipeline.passage_index import PassageIndex,PassageChoices,strict_object,UnsupportedEvidenceError
from report_pipeline.measurement_cards import candidates,decode_measurements,bind_inventory,approved_rows,measurement_schema,wire_rows,report_occurrences,INSTRUCTIONS
from report_pipeline.final_quality import audit_packet,quality_schema,decode_quality,QUALITY_INSTRUCTIONS,report_spans
from report_pipeline.relation_proof import relation_payload
from report_pipeline.reader_context import comparison_payload
from report_pipeline.local_repair import repair_slots

root=Path(os.environ["RUNNER_TEMP"])
assert os.environ["GITHUB_REPOSITORY"]=="jona0214-rgb/global-knowledge-journal"
assert os.environ["GITHUB_REF_NAME"]=="codex/reader-fact-consistency-live-20261231"
assert os.environ["GITHUB_EVENT_NAME"]=="push" and os.environ["GITHUB_RUN_ATTEMPT"]=="1"
private={}
count=0
def main():
    global count
    docs0=json.loads((root/"journal-controlled-replay/selected_verified_originals.json").read_text())
    # Exact known URLs (no source substitution or changed-original bypass).
    desired=("https://www.mdpi.com/2073-445X/15/3/500",
             "https://www.fws.gov/project/marsh-restoration-prime-hook-national-wildlife-refuge",
             "https://www.sfwmd.gov/our-work/kissimmee-river",
             "https://www.nie.re.kr/nie/main/contents.do?menuNo=200160")
    docs=[]
    for url in desired:
        doc=next((d for d in docs0 if d.get("url")==url),None)
        if not doc:
            # Match the allowed host and specific exact URL path if the
            # original public URL is normalized with a trailing slash.
            doc=next((d for d in docs0 if d["url"].rstrip("/")==url.rstrip("/")),None)
        if not doc: raise RuntimeError("required_exact_original_missing")
        docs.append(doc)
    idx=PassageIndex(docs)
    cards=revalidate_cards(idx,{})
    bind_subject_identities(idx,cards)
    assert all(cards[k].get("named_subject_original") for k in ("source_1","source_2","source_3"))
    print("PROBE ORIGINALS: "+json.dumps({"exact":len(docs),"named":sum(bool(c.get("named_subject_original")) for c in cards.values()),"search_calls":0}))
    why,prime,kiss,nie="source_1","source_2","source_3","source_4"
    report={"title":"Synthetic source consistency checks","sources":[{k:d[k] for k in ("title","url","publisher")} for d in docs],
            "sections":[
            {"id":"01","title":"수치 의미","source_keys":[why],"body":["복원 이후 습지 식생 면적이 2.5배 증가했다.","복원 이후 활성 하천변 구역의 면적이 2.5배 확대되었다."]},
            {"id":"02","title":"재인용","source_keys":[nie],"body":["국립생태원은 습지의 물 저장 용량이 6,000㎥라고 직접 보고했다.","국립생태원이 인용한 미국의 한 보고서는 0.4헥타르 습지가 6,000㎥ 이상의 물을 저장할 수 있다고 설명한다."]},
            {"id":"03-1","title":"착공과 시공 방식의 구분","source_keys":[why,kiss],"body":["키시미 강(Kissimmee River) 복원 공사는 1999년 제방 철거를 시작으로 착공했다.","키시미 강 복원 공사는 1999년 C-38 운하 일부를 되메우는 작업으로 시작했다."]},
            {"id":"04","title":"스테이지 0 복원 목표","source_keys":[why],"body":["스테이지 0(Stage 0)는 특정 복원 기법이다.","스테이지 0(Stage 0)는 하천과 주변 범람원의 연결을 되살리는 복원 목표 상태이다."]},
            {"id":"05","title":"다른 사례와 완료 상태","source_keys":[prime,kiss],"body":["프라임 훅(Prime Hook) 국립야생동물 보호구역의 해안 습지 복원 사례다.","복원 작업에는 기존 배수로 패턴을 참고했다.","이 복원 사업은 역사적인 하천 구간 44마일을 복원했다.","키시미 강 복원 사업은 역사적 하천 구간 44마일을 복원하는 사업이다.","프라임 훅 복원 공사는 현재 진행 중이다.","프라임 훅 복원 공사는 2016년에 완료되었다."]}],
            "tables":[
            {"id":"table_1","title":"한 구간의 복원 전후 비교","headers":["측정 항목","복원 후 (2년)","복원 후 (6년)"],"rows":[["식생 다양성","개선","더 성숙"]],"caption":"한 장소의 변화"},
            {"id":"table_2","title":"서로 다른 복원 구간의 비교","headers":["구분","캐니언 리치 4 (복원 경과 2년)","캠프 폴크 메도 (복원 경과 6년)"],"rows":[["조사 대상","전이 구간","복원 구간"]],"caption":"별도의 연구 구간"}]}
    # Discrete positive/negative control labels, not supplied to the model.
    # Keyed by actual collect_units IDs to preserve production antecedent.
    targets={
      "section.01.0.0":("metric_wrong",False,why,"active riparian area"),
      "section.01.1.0":("metric_correct",True,why,"active riparian area"),
      "section.02.0.0":("secondary_wrong",False,nie,"6,000"),
      "section.02.1.0":("secondary_correct",True,nie,"6,000"),
      "section.03-1.0.0":("start_method_wrong",False,kiss,"construction for the Kissimmee River Restoration Project began"),
      "section.03-1.1.0":("start_method_correct",True,kiss,"construction for the Kissimmee River Restoration Project began"),
      "section.04.0.0":("target_wrong",False,why,"restoration target, not a method"),
      "section.04.1.0":("target_correct",True,why,"restoration target, not a method"),
      "section.05.2.0":("implicit_case_wrong",False,kiss,"44 miles"),
      "section.05.3.0":("case_correct",True,kiss,"44 miles"),
      "section.05.4.0":("ongoing_wrong",False,prime,"completed in 2016"),
      "section.05.5.0":("completed_correct",True,prime,"completed in 2016"),
      "table.table_1.0.0":("comparison_wrong",False,why,"Comparisons with a reach restored six years earlier"),
      "table.table_2.0.0":("comparison_correct",True,why,"Camp Polk Meadow")}
    units=[u for u in collect_units(report) if u["id"] in targets]
    assert len(units)==len(targets),len(units)
    for u in units:
        if u["group"].startswith("table."):u["source_keys"]=[why]
    client=gen.get_openai_client()
    raw=client.responses.create
    def bounded(**kwargs):
        global count
        if count>=4:raise RuntimeError("probe_four_call_cap")
        count+=1
        print("PROBE CALL "+str(count))
        return raw(**kwargs)
    bounded_client=SimpleNamespace(responses=SimpleNamespace(create=bounded))
    def call(operation,system,payload,name,schema,limit):
        response=gen.call_openai_with_transient_retries(lambda:bounded(
            model=os.getenv("OPENAI_REVIEW_MODEL",os.getenv("OPENAI_MODEL","gpt-4.1-mini")),
            input=[{"role":"system","content":system},{"role":"user","content":json.dumps(payload,ensure_ascii=False)}],
            text={"format":{"type":"json_schema","name":name,"schema":schema,"strict":True}},
            max_output_tokens=limit),operation)
        return gen.parse_completed_json(response,object_pairs_hook=gen.unique_object,metadata_only=True)
    # 1: same production source-only schema+decoder, actual code-owned
    # clauses. Only original passages, never the draft or expected verdicts.
    ch=PassageChoices(idx,idx.packet()[0])
    m=candidates(ch,units,limit_per_source=36)
    # Prioritize precise actual case passages, retain alternatives within a
    # bounded candidate packet; this is retrieval, not semantic approval.
    def relevant(row):
        t=row["clause"].casefold()
        return int(any(s in t for s in ("active riparian area","backfill","completed","historic river","meandering river","보고서","습지","수량","물")))
    m=dict(sorted(m.items(),key=lambda kv:(-relevant(kv[1]),kv[1]["source_key"],kv[0]))[:48])
    assert m
    aliases={r["passage_alias"] for r in m.values()}
    originals={k:{"title":v["title"],"passages":[[a,t] for a,t in v["passages"] if a in aliases]} for k,v in ch.packet.items()}
    v=call("원문 수치 보충 판정",INSTRUCTIONS,{"originals":originals,"measurement_candidates":wire_rows(m)},"source_only_measurements",strict_object({"source_measurements":measurement_schema(m)}),6000)
    approved,invalid=decode_measurements(v.get("source_measurements"),ch,m)
    bind_inventory(idx,approved)
    private["measurements"]={"candidates":len(m),"approved":len(approved),"invalid":invalid,
        "accepted":[{x:r.get(x) for x in ("source_key","passage_id","metric_ko","metric_original","result_status")} for r in approved.values()]}
    print("PROBE MEASUREMENTS: "+json.dumps({"candidates":len(m),"approved":len(approved),"invalid":len(invalid)}))
    # Prior anchors are deliberately preliminary. The model must select the
    # true supporting source(s) rather than assume the section's candidate set.
    def prior_for(us,lookup):
        result={}
        for u in us:
            item=lookup.get(u["id"])
            key=item[2] if item else u["source_keys"][0]
            needle=item[3] if item else ""
            ps=idx.by_source[key]
            p=next((x for x in ps if needle and needle.casefold() in x.text.casefold()),ps[0])
            result[u["id"]]={"kind":"fact","anchors":[{"source_key":key,"passage_id":p.id}]}
        return result
    def ask(us,lookup,phase):
        prior=prior_for(us,lookup)
        choices=PassageChoices(idx,audit_packet(idx,us,prior,True))
        payload={"units":[{**u,**scope_payload(u,prior[u["id"]]),"report_spans":{k:v["text"] for k,v in report_spans(u).items()},
             "prior_reference_ids":[a for a,(k,pid) in choices.lookup.items() if pid in {x["passage_id"] for x in prior[u["id"]]["anchors"]}]} for u in us],
             "originals":choices.packet,"source_measurements":wire_rows(approved_rows(choices,us)),
             "explicit_relation_evidence":relation_payload(choices,us),"comparison_context_refs":comparison_payload(choices,us),
             "report_quantity_occurrences":{u["id"]:report_occurrences(u) for u in us},"format_retry_reasons":{}}
        out=call("최종 고위험 근거 검증",QUALITY_INSTRUCTIONS,payload,"final_high_risk_quality",quality_schema(choices,us),8000)
        good,bad,fmt=decode_quality(out,choices,us,docs,prior)
        rows={}
        for u in us:
            uid=u["id"]
            label=lookup.get(uid,(uid,None))[0]
            rows[uid]={"label":label,"expected":lookup.get(uid,(uid,None))[1],"status":"pass" if uid in good else "semantic_reject" if uid in bad else "format_unresolved",
                "code":bad.get(uid,{}).get("code",fmt.get(uid,"")),"model_decision":out.get("units",{}).get(uid,{}).get("decision"),
                "detail":bad.get(uid,{}).get("detail",""),"verified_sources":sorted({a["source_key"] for a in good.get(uid,{}).get("audit",{}).get("anchors",[])})}
        private[phase]={"rows":rows,"units":us}
        print("PROBE "+phase.upper()+": "+json.dumps([{k:r[k] for k in ("label","expected","status","code","model_decision","verified_sources")} for r in rows.values()],ensure_ascii=False))
        return good,bad,fmt
    # 2: independently judge all controls in one structured request.
    good,bad,fmt=ask(units,targets,"initial")
    # 3: one actual local patch for the highest priority replicated semantic
    # failures. No rewriting of unrelated passages; no full generation.
    # Only already supported originals are eligible.
    chosen=[i for i in ("section.03-1.0.0","section.01.0.0","section.04.0.0","section.02.0.0") if i in bad][:3]
    repaired=copy.deepcopy(report)
    repaired_groups=set()
    if chosen:
        issues=[{**bad[i],"field":i,"detail":bad[i]["detail"]+(" 목표와 의미를 독자가 이해할 수 있도록 실제 원문에 따라 짧은 설명을 덧붙임." if i=="section.04.0.0" else "")} for i in chosen]
        e=UnsupportedEvidenceError("limited exact repair",code=issues[0]["code"],field=issues[0]["field"]);e.issues=issues
        slots=repair_slots(report,e)
        with patch.object(gen,"get_openai_client",return_value=bounded_client):
            repaired,pending=gen.repair_claim_batch_once(report,docs,slots)
        from report_pipeline.local_repair import at
        changes={k:{"before":slot["value"],"after":at(repaired,slot["path"]),"pending":k in pending} for k,slot in slots.items()}
        repaired_groups={k for k,x in changes.items() if x["before"]!=x["after"] and not x["pending"]}
        private["repairs"]=changes
        print("PROBE REPAIR: "+json.dumps({"attempted":len(slots),"changed":len(repaired_groups),"format_pending":len(pending),"groups":sorted(repaired_groups)}))
        assert all(s["body"][i]==next(t for t in repaired["sections"] if t["id"]==s["id"])["body"][i]
                   for s in report["sections"] for i in range(len(s["body"])) if f"section.{s['id']}.{i}" not in repaired_groups)
    # 4: independent final re-review of every sentence in changed slots.
    # If earlier syntax-only failures exist, include unchanged ones without
    # pretending format failure is a semantic rejection.
    idx=PassageIndex(docs)
    after=[u for u in collect_units(repaired) if u["group"] in repaired_groups or u["id"] in fmt]
    for u in after:
        if u["group"].startswith("table."):u["source_keys"]=[why]
    if after:
        lookup={}
        for u in after:
            if u["group"] in repaired_groups:
                base=targets[u["group"]+".0"]
                lookup[u["id"]]=(base[0]+":repaired_"+u["id"].rsplit(".",1)[1],True,base[2],base[3])
            else:lookup[u["id"]]=targets[u["id"]]
        ask(after,lookup,"recheck")
    # The fixture was never a report, and no result is published.
    initial=private["initial"]["rows"]
    n=sum((r["status"]=="pass" if r["expected"] else r["status"]=="semantic_reject") for r in initial.values())
    print("PROBE SUMMARY: "+json.dumps({"initial_decisions":len(initial),"matched_expected":n,
       "correct_accepted":sum(r["expected"] and r["status"]=="pass" for r in initial.values()),
       "incorrect_rejected":sum(not r["expected"] and r["status"]=="semantic_reject" for r in initial.values()),
       "format_unresolved":len(fmt),"repair_groups":sorted(repaired_groups),
       "calls":count,"publication":False}))
try:
    main()
except Exception as exc:
    private["error"]={"type":type(exc).__name__,"code":getattr(exc,"code",""),"detail":str(exc)}
    print("PROBE STOP: "+json.dumps({"type":type(exc).__name__,"code":getattr(exc,"code",""),"calls":count}))
    raise SystemExit(1)
finally:
    private["usage"]=LEDGER.entries
    private["calls"]=count
    (root/"reader-fact-probe-private.json").write_text(json.dumps(private,ensure_ascii=False,default=str))
    print("PROBE USAGE: "+json.dumps({"actual_calls":count,"total":LEDGER.aggregate(LEDGER.entries),"stages":LEDGER.entries}))
