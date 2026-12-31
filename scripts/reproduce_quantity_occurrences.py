"""Read-only original-document replay, using explicit HUMAN fixture
annotations and synthetic final decisions. No model, no publication.
The 11 prior cases are reproduced without claiming live semantic accuracy.
"""
import argparse,json,re
from pathlib import Path
from urllib.parse import urlsplit
from report_pipeline.passage_index import PassageIndex,PassageChoices
from report_pipeline.source_fact_cards import bind_subject_identities,revalidate_cards
from report_pipeline.measurement_cards import candidates,decode_measurements,bind_inventory,approved_rows,report_occurrences
from report_pipeline.final_quality import decode_quality,quality_schema,required_bindings,required_checks,CHECKS,BINDINGS,REFS
from report_pipeline.relation_proof import relation_payload

def run(docs):
    by_host={urlsplit(d["url"]).hostname:d for d in docs}
    selected=[by_host[x] for x in ("www.mdpi.com","www.nie.re.kr","www.fws.gov","www.sfwmd.gov")]
    idx=PassageIndex(selected);bind_subject_identities(idx,revalidate_cards(idx,{}))
    packet,_=idx.packet();ch=PassageChoices(idx,packet)
    def pick(key,*cues):
        return max(idx.by_source[key],key=lambda p:sum(c.casefold() in p.text.casefold() for c in cues))
    def alias(p):return next(a for a,(_,pid) in ch.lookup.items() if pid==p.id)
    metric=pick("source_1","active riparian area","2.5-fold")
    stage=pick("source_1","restoration target","not a method")
    culture=pick("source_2","종교적","고고학적","문화적")
    prime=pick("source_3","completed in 2016","Hurricane Sandy")
    kiss=pick("source_4","completion of the construction","July 2021")
    monitoring=pick("source_4","comprehensive monitoring","assessment program","project completion")
    tests=[]
    def add(label,text,group,key,anchors,expect,context=""):
        tests.append(({"id":label,"group":group,"text":text,"context":context,"source_keys":[key]},expect,anchors))
    add("culture_supported","일부 습지는 종교적·역사적·고고학적·문화적 의미를 지닌다.","section.03-3.2","source_2",[culture],"pass","사회·문화적 가치")
    add("metric_area_supported","활성 하천변 구역 면적 | 복원 2년 후 2.5배 증가","table.table_1.0","source_1",[metric],"pass","관측 지표 | 복원 후 변화")
    add("metric_flood_wrong","홍수 조절 능력 | 복원 2년 후 2.5배 증가","table.table_1.1","source_1",[metric],"revise","관측 지표 | 복원 후 변화")
    add("metric_diversity_wrong","식생 다양성 | 복원 2년 후 2.5배 증가","table.table_1.2","source_1",[metric],"revise","관측 지표 | 복원 후 변화")
    add("stage_target_supported","스테이지 0(Stage 0)는 하나의 특정 시공 기법이 아니라 복원 목표 상태다.","section.04.0","source_1",[stage],"pass","복원 접근법")
    add("stage_method_wrong","스테이지 0(Stage 0)는 하나의 특정 시공 기법이다.","section.04.1","source_1",[stage],"revise","복원 접근법")
    add("prime_complete_supported","프라임 훅 복원 사업은 2016년에 완료됐다.","section.05.0","source_3",[prime],"pass","실제 사업 상태")
    add("prime_ongoing_wrong","프라임 훅 복원 공사는 2016년에 시작되어 현재도 진행 중이다.","section.05.1","source_3",[prime],"revise","실제 사업 상태")
    add("kiss_complete_supported","키시미 강 복원 공사는 2021년에 완료됐고, 이후 생태계 반응을 평가한다.","section.05.2","source_4",[kiss,monitoring],"pass","공사 상태와 평가")
    add("kiss_ongoing_wrong","키시미 강 복원 공사는 현재 진행 중이다.","section.05.3","source_4",[kiss,monitoring],"revise","공사 상태와 평가")
    add("wrong_source","키시미 강 복원 공사는 2016년에 완료됐다.","section.05.4","source_3",[prime],"revise","실제 사업 상태")
    units=[u for u,_,_ in tests]
    rows=candidates(ch,units,limit_per_source=1000,preferred_ids={p.id for _,_,ps in tests for p in ps})
    def literal(text,phrases):
        for phrase in phrases:
            m=re.search(re.escape(phrase),text,re.I)
            if m:return m.group()
        return None
    def annotate(key,kind,value,phrases,ko,prefer,status="observed"):
        options=[r for r in rows.values() if r["source_key"]==key and (r["quantity_type"],r["value"])==(kind,value)]
        options.sort(key=lambda r:(r["passage_id"]!=prefer.id,r["start"]))
        for c in options:
            p=ch.resolve(c["passage_alias"])
            phrase=literal(c["clause"] if kind not in {"year","calendar_year"} else p.text,phrases)
            if not phrase:continue
            time=literal(p.text,("Two years after restoration","2 years after restoration","July 2021","2016")) if kind in {"year","calendar_year"} else literal(p.text,("Two years after restoration","2 years after restoration"))
            if kind in {"year","calendar_year"} and (not time or c["literal"] not in time):time=c["literal"]
            ids=[cid for cid in c["metric_clause_ids"] if phrase.casefold() in c["clause_choices"][cid]["text"].casefold()]
            if not ids:continue
            time_ids=[cid for cid,span in c["clause_choices"].items() if time and time.casefold() in span["text"].casefold()]
            if kind in {"year","calendar_year"}:time_ids=[c["numeric_clause_id"]]
            value_row={"occurrence_id":c["occurrence_id"],"metric_clause_id":ids[0],"metric_ko":ko,"context_clause_id":None,
                       "time_clause_id":time_ids[0] if time_ids else None,"comparator_clause_id":None,"result_status":status}
            good,bad=decode_measurements([value_row],ch,rows)
            if good:return good,c
        raise AssertionError(("missing_exact_measurement",key,kind,value,len(options)))
    area,c=annotate("source_1","fold","2.5",("active riparian area",),"활성 하천변 구역 면적",metric)
    assert "species richness" not in c["clause"].casefold() and "structural diversity" not in c["clause"].casefold()
    # Deliberately attempt a neighboring variable as the exact measured phrase.
    neighbor=next((cid for cid,span in c["clause_choices"].items() if "species richness" in span["text"].casefold() and cid!=c["numeric_clause_id"]),"unknown_neighbor")
    invalid_proposal={"occurrence_id":c["occurrence_id"],"metric_clause_id":neighbor,"metric_ko":"식생 다양성",
                      "context_clause_id":None,"time_clause_id":None,"comparator_clause_id":None,"result_status":"observed"}
    assert not decode_measurements([invalid_proposal],ch,rows)[0]
    year,_=annotate("source_1","year","2",("restoration",),"복원 이후 관측 기간",metric,"date_or_duration")
    a,_=annotate("source_3","calendar_year","2016",("restoration project","restoration","project"),"복원 사업 완료 시점",prime,"date_or_duration")
    b,_=annotate("source_4","calendar_year","2021",("completion of the construction","construction","completion"),"복원 공사 완료 시점",kiss,"date_or_duration")
    bind_inventory(idx,{**area,**year,**a,**b})
    approved=approved_rows(ch,units,limit_per_source=1000)
    results={}
    for u,expect,ps in tests:
        if expect=="revise":
            row={"decision":"revise","reason":"metric_meaning_mismatch" if u["id"].startswith("metric") else "unsupported_claim","detail":"합성 판정: 원문이 주장 의미를 뒷받침하지 않음"}
        else:
            selected_aliases=[alias(p) for p in ps]
            qbind={};metric_alias=None
            for qid,q in report_occurrences(u).items():
                r=next(r for r in approved.values() if r["source_key"] in u["source_keys"] and (r["quantity_type"],r["value"])==(q["kind"],q["value"]))
                qbind[qid]=r["occurrence_id"];selected_aliases.append(r["passage_alias"])
                if q["kind"] not in {"year","calendar_year"}:metric_alias=r["passage_alias"]
            selected_aliases=list(dict.fromkeys(selected_aliases))
            assert len(selected_aliases)<=4
            bindings={k:("r0" if k.startswith("report_") else metric_alias if k=="original_metric" and metric_alias else selected_aliases[0]) if k in required_bindings(u) else None for k in BINDINGS}
            row={"decision":"pass","checks":{k:"match" if k in required_checks(u) else "not_applicable" for k in CHECKS},
                 "bindings":bindings,**dict(zip(REFS,selected_aliases+[None]*(4-len(selected_aliases))))}
            if qbind:row["quantity_bindings"]=qbind
        good,bad,invalid=decode_quality({"units":{u["id"]:row}},ch,[u],selected,{u["id"]:{"kind":"fact"}})
        got="pass" if good else "revise" if bad else "format_invalid"
        results[u["id"]]={"expected":expect,"gate":got,"invalid":invalid,"rejected":{k:v["code"] for k,v in bad.items()}}
    # In addition to the original mock rejections, deliberately feed the
    # observed erroneous model PASS to the new deterministic relation gate.
    u=next(u for u,_,_ in tests if u["id"]=="stage_method_wrong")
    stage_relation=relation_payload(ch,[u])[u["id"]]["original_relation_cards"]
    assert any(s["role"]=="method" and s["polarity"]=="negated" for s in stage_relation),"explicit original negated method relation unavailable"
    ref=next(s["passage_aliases"][0] for s in stage_relation if s["role"]=="method" and s["polarity"]=="negated")
    mock_pass={"decision":"pass","checks":{k:"match" if k in required_checks(u) else "not_applicable" for k in CHECKS},
               "bindings":{k:("r0" if k.startswith("report_") else ref) if k in required_bindings(u) else None for k in BINDINGS},
               **dict(zip(REFS,[ref,None,None,None]))}
    good,bad,invalid=decode_quality({"units":{u["id"]:mock_pass}},ch,[u],selected,{u["id"]:{"kind":"fact"}})
    assert not good and not invalid and bad[u["id"]]["code"]=="claim_relation_contradiction",("false_model_pass_not_blocked",bad,invalid)
    # Same source, same named term, correct positive/negative characterization
    # must remain eligible rather than being blocked by a generic rule.
    correct=next(u for u,_,_ in tests if u["id"]=="stage_target_supported")
    rr=relation_payload(ch,[correct])[correct["id"]]["original_relation_cards"]
    aliases=list(dict.fromkeys(a for s in rr for a in s["passage_aliases"]))
    assert aliases
    common=next((a for a in aliases if {s["role"] for s in rr if a in s["passage_aliases"] and ((s["role"]=="target" and s["polarity"]=="affirmed") or (s["role"]=="method" and s["polarity"]=="negated"))}=={"target","method"}),None)
    assert common,"source target/method relation pair missing"
    pos={"decision":"pass","checks":{k:"match" if k in required_checks(correct) else "not_applicable" for k in CHECKS},
         "bindings":{k:("r0" if k.startswith("report_") else common) if k in required_bindings(correct) else None for k in BINDINGS},**dict(zip(REFS,[common,None,None,None]))}
    good,bad,invalid=decode_quality({"units":{correct["id"]:pos}},ch,[correct],selected,{correct["id"]:{"kind":"fact"}})
    assert not bad and not invalid and good and len([r for r in good[correct["id"]]["relation_proofs"] if r["mode"]=="explicit_bound"])==2
    print("RELATION ADVERSARIAL REPLAY: "+json.dumps({"original_negative_method_cue":True,"wrong_mock_pass_blocked":True,"correct_target_and_negated_method_bound":2,"paid_calls":0}))
    print("OCCURRENCE REPLAY: "+json.dumps({"cases":len(tests),"correct_mock_contract":sum(v["expected"]==v["gate"] for v in results.values()),"source_only_bound_occurrences":len(approved),"neighbor_metric_literal_blocked":True,"paid_calls":0,"results":results},ensure_ascii=False))
    assert all(v["expected"]==v["gate"] for v in results.values()),"mock contract regression"

if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("path");run(json.loads(Path(p.parse_args().path).read_text()))
