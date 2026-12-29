"""Read-only same-byte old/new identity comparison; no OpenAI calls, no raw text saved."""
import copy
import json
import subprocess
import types
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch
from report_pipeline import source_documents as sd
from report_pipeline import document_identity as current
from report_pipeline.official_sources import WETLAND_LEADS, identity_for_url
from report_pipeline.text_integrity import decode_html
from report_pipeline.cache_url import attempt_key

BASE="8f2e74051b9c9766864aec2f90a9d94f2569e77e"
ROOT=Path(__file__).resolve().parents[1]
old=types.ModuleType("report_pipeline._legacy_identity_repro")
old.__package__="report_pipeline"
raw=subprocess.check_output(["git","show",BASE+":scripts/report_pipeline/document_identity.py"],cwd=ROOT)
exec(compile(raw,"legacy_document_identity.py","exec"),old.__dict__)
captured={}
extract=sd.extract_document

def comparing_extract(data,content_type,charset=None,document_url=""):
    meta,body=extract(data,content_type,charset,document_url)
    if content_type in {"text/html","application/xhtml+xml"}:
        raw_html,_=decode_html(data,charset)
        rows,heading=old.html_identity(raw_html)
        old_parser=sd.DocumentParser()
        old_parser.feed(raw_html)
        previous=copy.deepcopy(meta)
        previous.pop("official_identity_evidence",None)
        previous["identity_records"]=rows[:10]+old.origin_records("".join(old_parser.parts))[:6]
        if heading and old.norm(heading) in old.norm(body):
            previous["identity_heading"]=[heading]
        else:
            previous.pop("identity_heading",None)
        captured[document_url]=previous
    return meta,body

def compare_doc(row):
    url,title,hint=row
    try:
        doc=sd.retrieve_document({"url":url,"title":"","discovery":"reproduction"})
    except Exception as exc:
        return {"url":url,"read":False,"reason":str(exc) if isinstance(exc,sd.EvidenceError) else type(exc).__name__}
    previous={**doc,"document_metadata":captured.get(doc["document_url"],doc["document_metadata"])}
    b,berr=old.publisher_proof(previous);a,aerr=current.publisher_proof(doc)
    expected=identity_for_url(doc["document_url"])
    aliases={current.org_key(x) for x in (expected[0],*expected[1])} if expected else set()
    def status(x,err):
        if err:return "conflict"
        if x is None:return "unresolved"
        return "correct" if current.org_key(x["name"]) in aliases else "unexpected"
    return {"url":url,"read":True,"before":status(b,berr),"after":status(a,aerr),
            "before_method":b["method"] if b else None,"after_method":a["method"] if a else None,
            "before_name":b["name"] if b else None,"after_name":a["name"] if a else None,
            "original_sha256":doc["document_sha256"]}

if __name__=="__main__":
    with patch.object(sd,"extract_document",side_effect=comparing_extract),ThreadPoolExecutor(max_workers=4) as pool:
        result=list(pool.map(compare_doc,WETLAND_LEADS[:8]))
    for row in result:print("Same-byte identity fixture: "+json.dumps(row,ensure_ascii=False))
    readable=[r for r in result if r["read"]]
    before=dict(Counter(r["before"] for r in readable));after=dict(Counter(r["after"] for r in readable))
    summary={"attempted":len(result),"read":len(readable),"before":before,"after":after,
             "target_identity_rate":.9,"actual_rate":round(after.get("correct",0)/len(readable),3) if readable else 0,
             "scope":"fresh retrieved bytes compared with old and improved code; not previous failed job bytes or semantic qualification"}
    print("Same-byte identity reproduction summary: "+json.dumps(summary,ensure_ascii=False))
    # Require a meaningful deterministic improvement without new wrong issuer
    # names before the user-authorized paid source-only test.
    improved=after.get("correct",0)>before.get("correct",0) or after.get("correct",0)/max(1,len(readable))>=.9
    if len(readable)<3 or not improved or any(r["after"]=="unexpected" for r in readable):
        print("Reproduction gate: not passed; skip paid API test")
        sys.exit(1)
    print("Reproduction gate: passed")
