"""No-paid check on revalidated cached originals; not a final AI verdict."""
import argparse,json
from pathlib import Path
from report_pipeline.event_cards import ReportPassageIndex as PassageIndex
from report_pipeline.passage_index import PassageChoices,UnsupportedEvidenceError
from report_pipeline.measurement_cards import candidates,seed_explicit_measurements,bind_inventory,approved_rows
from report_pipeline.final_quality import decode_quality,required_bindings,required_checks,CHECKS,BINDINGS,REFS,quality_schema
from report_pipeline.claim_context import comparison_design_passages,enforce_comparison_context
from report_pipeline.source_fact_cards import revalidate_cards,bind_subject_identities
from report_pipeline.quantity_match import quantities,missing_quantities

def run(docs0):
    from urllib.parse import urlsplit
    hosts=("www.sfwmd.gov","www.mdpi.com","www.fws.gov")
    docs=[next(d for d in docs0 if urlsplit(d["url"]).hostname==h) for h in hosts]
    idx=PassageIndex(docs);ch=PassageChoices(idx,idx.packet()[0])
    bind_subject_identities(idx,revalidate_cards(idx,{}))
    def u(label,text,keys,group="section.03-1.0",context=""):
        return {"id":group+".0","group":group,"text":text,"context":context,"source_keys":keys}
    start=u("start","키시미 강 복원 공사는 1999년 C-38 운하 일부를 되메우는 작업으로 시작했다.",["source_1","source_2"])
    mile=u("mile","키시미 강은 역사적 하천 구간 44마일을 복원 대상으로 삼았다.",["source_1","source_3"])
    rows=candidates(ch,[start,mile],limit_per_source=36)
    cards,routes=seed_explicit_measurements(ch,rows)
    bind_inventory(idx,cards)
    available=approved_rows(ch,[start,mile])
    a=next((r for r in available.values() if r["source_key"]=="source_1" and r["value"]=="1999" and r["quantity_type"]=="calendar_year" and "backfilling" in r["metric_original"].lower()),None)
    b=next((r for r in available.values() if r["source_key"]=="source_1" and r["value"]=="44" and r["quantity_type"]=="mile"),None)
    print("EXACT EVENT ROUTES: "+json.dumps({"candidate_count":len(rows),"seeded":len(cards),"year_1999_present":"1999" in docs[0]["document_text"],
      "explicit_start_card":bool(a),"mile_44_card":bool(b),"ids":routes}))
    assert a and b,"exact date and length occurrence not retained"
    def mock_row(v,c):
        alias=c["passage_aliases"][0];needed=required_bindings(v)
        return {"decision":"pass","checks":{k:"match" if k in required_checks(v) else "not_applicable" for k in CHECKS},
                "bindings":{k:(("r0" if k.startswith("report_") else alias) if k in needed else None) for k in BINDINGS},
                **dict(zip(REFS,[alias,None,None,None])),"quantity_bindings":{"q1":c["occurrence_id"]}}
    results={}
    for label,text,card,expect in (
        ("start_correct",start["text"],a,"pass"),
        ("start_wrong","키시미 강 복원 공사는 1999년 제방 철거를 시작으로 착공했다.",a,"claim_event_method_conflict"),
        ("phase_wrong","키시미 강 복원 공사는 1999년 완료됐다.",a,"claim_event_phase_conflict"),
        ("mile_correct",mile["text"],b,"pass")):
        v={**(start if card is a else mile),"text":text}
        schema=quality_schema(ch,[v])["properties"]["units"]["properties"][v["id"]]
        assert "anyOf" in schema,"positive option absent after seed"
        good,bad,invalid=decode_quality({"units":{v["id"]:mock_row(v,card)}},ch,[v],docs,{v["id"]:{"kind":"fact"}})
        actual="pass" if good else bad.get(v["id"],{}).get("code","format_error")
        results[label]=actual
        assert actual==expect,(label,actual)
    table=u("compare","식생 다양성 | 개선 | 성숙","source_2".split(),
      "table.table_1.0","한 구간의 복원 전후 비교 | 항목 | 복원 후 (2년) | 복원 후 (6년)")
    designed=comparison_design_passages(idx,table,{"source_2"})
    assert designed,"explicit distinct-site comparison original not retained"
    selected=next((p for p in idx.by_source["source_2"] if "active riparian area" in p.text and p.id not in {x.id for x in designed}),idx.by_source["source_2"][0])
    try:enforce_comparison_context(table,[selected],idx)
    except UnsupportedEvidenceError as exc:
        assert exc.code=="claim_comparator_header_conflict";results["comparison_wrong"]=exc.code
    else:raise AssertionError("same-site comparison accepted")
    correct={**table,"context":"서로 다른 복원 구간 비교 | 지표 | 캐니언 리치 4 (복원 경과 2년) | 캠프 폴크 메도 (복원 경과 6년)"}
    enforce_comparison_context(correct,[selected],idx);results["comparison_correct"]="pass"
    assert missing_quantities("44마일",["44 square miles"])
    print("EXACT SOURCE NO-API REPLAY: "+json.dumps({"cases":results,"comparison_source_passages":[p.id for p in designed],"selected_non_design_passage":selected.id,"paid_api_calls":0}))
    return results
if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("originals");run(json.loads(Path(p.parse_args().originals).read_text()))
