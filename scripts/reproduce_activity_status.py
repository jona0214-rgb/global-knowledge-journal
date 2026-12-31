"""Prior incident replay on exact revalidated original. Zero paid API calls.
The historical wetland original is ONLY a regression; other domains are
covered by synthetic unit tests and future generation uses different topics."""
import argparse,json
from pathlib import Path
from urllib.parse import urlsplit
from report_pipeline.event_cards import ReportPassageIndex
from report_pipeline.passage_index import PassageChoices
from report_pipeline.source_fact_cards import revalidate_cards,bind_subject_identities
from report_pipeline.status_cards import source_status_cards,report_status,check_status
from report_pipeline.final_quality import required_checks,required_bindings,decode_quality,CHECKS,BINDINGS,REFS

def run(docs0):
    doc=next(d for d in docs0 if urlsplit(d["url"]).hostname=="www.fws.gov")
    idx=ReportPassageIndex([doc]);ch=PassageChoices(idx,idx.packet()[0])
    bind_subject_identities(idx,revalidate_cards(idx,{}))
    cards=source_status_cards(idx,"source_1")
    print("EXACT STATUS CARDS: "+json.dumps([{k:c[k] for k in ("id","passage_id","phase","state","year","mode","source_as_of")} for c in cards],ensure_ascii=False))
    assert any(c["phase"]=="construction" and c["state"]=="completed" for c in cards)
    # Replicate actual erroneous AI pass: it used the first passage. The
    # code must independently inspect explicit status cards in that source.
    alias=next(a for a,(k,pid) in ch.lookup.items() if pid==idx.by_source["source_1"][0].id)
    cases=[("ongoing_wrong","프라임 훅 복원 공사는 현재 진행 중이다.","claim_activity_status_conflict"),
           ("completed_correct","프라임 훅 복원 공사는 완료됐다.","pass")]
    results={}
    for label,text,expected in cases:
        unit={"id":"section.05.0.0","group":"section.05.0","text":text,"source_keys":["source_1"],"context":"","report_as_of":"2026-12-29"}
        needed=required_bindings(unit)
        row={"decision":"pass","checks":{k:"match" if k in required_checks(unit) else "not_applicable" for k in CHECKS},
             "bindings":{k:(("r0" if k.startswith("report_") else alias) if k in needed else None) for k in BINDINGS},
             **dict(zip(REFS,[alias,None,None,None]))}
        good,bad,invalid=decode_quality({"units":{unit["id"]:row}},ch,[unit],[doc],{unit["id"]:{"kind":"fact"}})
        actual="pass" if good else bad.get(unit["id"],{}).get("code","format_unresolved")
        assert actual==expected,(label,actual)
        results[label]=actual
        if good:assert good[unit["id"]]["status_proofs"]
    # This is non-veto, not semantic approval: the construction completion
    # card cannot establish whether monitoring actually continues.
    unit={"id":"section.05.0.0","group":"section.05.0","text":"프라임 훅의 사후 모니터링은 현재 진행 중이다.","source_keys":["source_1"],"context":"","report_as_of":"2026-12-29"}
    check_status(unit,ch,{alias})
    results["different_activity_non_veto"]="not_blocked"
    print("EXACT STATUS REPLAY: "+json.dumps({"results":results,"source_status_cards":len(cards),"paid_api_calls":0,"scope":"old incident regression only"}))
    return results
if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("originals");run(json.loads(Path(p.parse_args().originals).read_text()))
