"""Observational human-review transport. No review result influences publication.

Raw trace is runner-local; public artifacts contain only reader-facing text and
controlled metadata. Exact bounded source snippets and model explanations can
leave the runner only as an encrypted recipient-only packet.
"""
from __future__ import annotations

import argparse
from collections import Counter
from datetime import datetime, timezone
from hashlib import sha256
from html import escape, unescape
import json
import os
from pathlib import Path
import re
import subprocess

from .error_review import SECRET, atomic, source_url

SCHEMA = "journal-human-review-v1"
MAX_EVENTS = 2400
MAX_PASSAGE_PREVIEWS = 6
MAX_CONTROLS = 8
VERDICTS = ("PASS", "PASS_WITH_WARNING", "REVISE", "FAIL", "UNVERIFIABLE", "SYSTEM_ERROR")
TYPES = ("FALSE_POSITIVE", "FACT_ERROR", "EVIDENCE_LINK", "CONTEXT", "TRANSLATION", "NUMERIC", "WRITING", "SYSTEM", "OTHER")
SEVERITIES = ("MINOR", "MAJOR", "CRITICAL")
ACTIONS = ("KEEP", "REWRITE", "CHANGE_SOURCE", "REMOVE", "FIX_SYSTEM", "DEFER")
FIELDS = {"verdict", "error_type", "severity", "action", "comment", "suggested_text", "reviewed_at"}
ID = re.compile(r"[A-Za-z0-9_.-]{1,150}")

def now():
    return datetime.now(timezone.utc).isoformat()

def digest(value):
    return sha256(json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()).hexdigest()

def code(value):
    return value if isinstance(value, str) and ID.fullmatch(value) else ""

def txt(value, limit=1600):
    return SECRET.sub("[보안상 생략]", value)[:limit] if isinstance(value, str) else ""

def obj(value):
    return value if isinstance(value, dict) else {}

def seq(value):
    return value if isinstance(value, (list, tuple)) else []

def root():
    value = os.getenv("REPORT_ERROR_REVIEW_DIR", "")
    return Path(value) if value else None

def read_trace(path):
    if not path.is_file():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]

def read_json(path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default

def _append(event):
    folder = root()
    if not folder:
        return
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / "human-review-trace.jsonl"
    # An execution can never be failed by telemetry. Bound storage by count.
    if path.exists() and path.stat().st_size > 12_000_000:
        atomic(folder/"human-review-truncated","true")
        return
    with path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(event, ensure_ascii=False, separators=(",", ":")) + "\n")

def _source_meta(key, document):
    return {"source_key": code(key), "title": txt(document.get("title"), 300),
            "publisher": txt(document.get("publisher"), 160),
            "url": unescape(source_url(document.get("url"))),
            "document_sha256": code(document.get("document_sha256")) or (sha256(document["document_text"].encode()).hexdigest() if isinstance(document.get("document_text"),str) else "")}

def _references(choices, keys, aliases, verified_ids=()):
    allowed = set(keys)
    selected = []
    invalid = []
    for alias in aliases:
        if alias not in choices.lookup:
            invalid.append(code(alias) or "invalid_id")
            continue
        key, pid = choices.lookup[alias]
        if key not in allowed:
            invalid.append(code(alias) or "invalid_id")
            continue
        if pid not in selected:
            selected.append(pid)
    offered = [pid for key,pid in choices.lookup.values() if key in allowed]
    verified = [pid for pid in dict.fromkeys(verified_ids) if pid in offered]
    adjacent = []
    for pid in selected+verified:
        if pid in offered:
            i=offered.index(pid)
            adjacent.extend(offered[max(0,i-1):i+2])
    # Store exact selected refs first, then deterministic shown context candidates.
    # Candidates are NOT claimed as supporting evidence.
    previews = []
    for pid in dict.fromkeys(selected + verified + adjacent + offered[:MAX_PASSAGE_PREVIEWS]):
        if len(previews) >= MAX_PASSAGE_PREVIEWS:
            break
        p = choices.index.by_id.get(pid)
        if not p:
            continue
        previews.append({"source_key": p.source_key, "passage_id": p.id,
                         "start": p.start, "end": p.end, "sha256": p.sha256,
                         "role": "selected" if pid in selected else "verified" if pid in verified else "shown_candidate",
                         "excerpt": txt(p.text, 240)})
    # Record the complete exact roster (IDs only), without claiming excerpts
    # beyond the bounded previews were retained.
    return {"offered_passage_ids": offered, "selected_passage_ids": selected, "verified_passage_ids":verified,
            "invalid_aliases": invalid, "passage_previews": previews,
            "preview_limit": MAX_PASSAGE_PREVIEWS}

def _record(unit, stage, status, reason, classification, detail, choices=None,
            aliases=(), ai_status="", ai_reason="", ai_kind="", after="",
            origin="unknown", model="", ai_detail="", verified_ids=()):
    keys = [code(k) for k in seq(unit.get("source_keys")) if code(k)]
    event = {"field": code(unit.get("id")), "group": code(unit.get("group")),
             "claim": txt(unit.get("text"), 8000), "context": txt(unit.get("context"), 3500),
             "after_text": txt(after, 8000), "stage": code(stage),
             "status": code(status), "reason_code": code(reason),
             "classification": code(classification), "origin": code(origin),
             "model": code(model), "ai_status": code(ai_status), "ai_reason": code(ai_reason),
             "ai_kind": code(ai_kind), "private_detail": txt(detail, 800), "private_ai_detail":txt(ai_detail,800),
             "source_keys": keys, "at": now(), "sources": [],
             "evidence": {"offered_passage_ids": [], "selected_passage_ids": [], "verified_passage_ids":[],
                          "invalid_aliases": [], "passage_previews": [], "preview_limit": MAX_PASSAGE_PREVIEWS}}
    event["claim_sha256"]=digest(event["claim"]) if event["claim"] else ""
    folder=root()
    if folder is not None:
        snap=read_json(folder/"snapshot.json",{})
        event["snapshot_sha256"]=digest(snap["body"]) if snap.get("body") else ""
        event["snapshot_phase"]=code(snap.get("phase"))
    if choices is not None:
        event["sources"] = [_source_meta(k, choices.index.documents[k]) for k in keys
                            if k in choices.index.documents]
        event["evidence"] = _references(choices, keys, [a for a in aliases if isinstance(a, str)],verified_ids)
    _append(event)

def _guard(fn):
    def guarded(*args, **kwargs):
        if not root():
            return
        try:
            fn(*args, **kwargs)
        except Exception as exc:
            # NEVER print raw user/source/model content or affect the result.
            print("Human review telemetry unavailable:", type(exc).__name__)
    return guarded

@_guard
def claim_batch(units, choices, value, outcome, *, stage, model, expanded=False, all_units=()):
    rows = obj(obj(value).get("claims"))
    for u in units:
        uid = u["id"]
        context= " ".join(x["text"] for x in all_units if x.get("group")==u.get("group"))
        u={**u,"context": "\n".join(filter(None,[u.get("context"),context]))}
        row = obj(rows.get(uid))
        failure = outcome.unresolved.get(uid)
        passed = outcome.passed.get(uid)
        raw = code(row.get("status"))
        if failure:
            origin = "model" if raw in ("unsupported", "insufficient_context") and failure.get("classification") != "format" else "local_validation"
            _record(u, stage, "rejected" if failure.get("classification") != "format" else "system_error",
                    failure.get("code"), failure.get("classification"), failure.get("detail"),
                    choices, seq(row.get("passage_ids")), raw, row.get("reason_code"), row.get("kind"),
                    origin=origin, model=model,ai_detail=row.get("detail",""))
        elif passed and passed.get("verdict") == "supported":
            _record(u, stage, "supported", "none", "semantic", "", choices, seq(row.get("passage_ids")),
                    raw, row.get("reason_code"), row.get("kind"), origin="model_and_local", model=model,verified_ids=[a.get("passage_id") for a in passed.get("anchors",[])])
        # Nonclaims are not factual control-sample candidates.

@_guard
def whole_issues(report, choices, value, model):
    from .claim_evidence import collect_units
    units = collect_units(report)
    for issue in seq(obj(value).get("issues")):
        if not isinstance(issue, dict):
            continue
        field = code(issue.get("field"))
        # Whole reviewer identifies a group, never pretend this is a single sentence.
        group = [u for u in units if u["group"] == field]
        if group:
            u = {"id": field, "group": field, "text": " ".join(u["text"] for u in group),
                 "source_keys": list(dict.fromkeys(k for u in group for k in u["source_keys"])),
                 "context": group[0].get("context", "")}
        else:
            u = {"id": field, "text": "", "source_keys": []}
        _record(u, "whole_review", "rejected", issue.get("code"), "semantic", issue.get("detail"),
                choices, ai_status="rejected", ai_reason=issue.get("code"), origin="model", model=model,ai_detail=issue.get("detail",""))

@_guard
def final_batch(units, choices, value, good, bad, invalid, model):
    from .final_quality import REFS
    rows = obj(obj(value).get("units"))
    for u in units:
        uid = u["id"]
        row = obj(rows.get(uid))
        aliases = [row.get(k) for k in REFS if isinstance(row.get(k), str)]
        decision = code(row.get("decision"))
        if uid in bad:
            e = bad[uid]
            _record(u, "final_review", "rejected", e.get("code"), e.get("classification"), e.get("detail"),
                    choices, aliases, decision, row.get("reason"), origin="model" if decision == "revise" else "local_validation", model=model,ai_detail=row.get("detail",""))
        elif uid in invalid:
            _record(u, "final_review", "system_error", invalid[uid], "format", "",
                    choices, aliases, decision, row.get("reason"), origin="local_validation", model=model)
        elif uid in good:
            _record(u, "final_review", "supported", "none", "semantic", "", choices, aliases, decision,
                    origin="model_and_local", model=model,verified_ids=[a.get("passage_id") for a in obj(good[uid].get("audit")).get("anchors",[])])

@_guard
def claim_schema_error(units,choices,exc):
    field=getattr(exc,"field","")
    actual=[u for u in units if u.get("id")==field]
    if not actual and getattr(exc,"code","")=="choice_no_allowed_source":
        actual=[u for u in units if not set(u.get("source_keys",[])).intersection(choices.packet)]
    for u in actual:
        _record(u,"claim_schema","system_error",getattr(exc,"code","claim_schema_error"),"format",
                "",choices,origin="local_validation",ai_status="not_called")

@_guard
def repair_schema_error(group, slot, choices, exc):
    val = slot.get("value")
    u = {"id": group, "group": group, "text": " | ".join(map(str,val)) if isinstance(val,list) else val,
         "context": slot.get("context"), "source_keys": list(slot.get("source_keys", []))}
    _record(u, "repair_schema", "system_error", getattr(exc,"code","repair_schema_error"),
            "format", "", choices, origin="local_validation", ai_status="not_called")

@_guard
def repair_change(group, slot, choices, new_text, outcome, aliases=(), added_sources=()):
    val = slot.get("value")
    u = {"id":group, "group":group, "text":" | ".join(map(str,val)) if isinstance(val,list) else val,
         "context":slot.get("context"),"source_keys":list(dict.fromkeys(list(slot.get("source_keys",[]))+list(added_sources)))}
    after = " | ".join(map(str,new_text)) if isinstance(new_text,list) else new_text
    raw=obj(aliases)
    refs=list(seq(raw.get("passage_ids")))+[raw.get("additional_ref_1"),raw.get("additional_ref_2")] if isinstance(aliases,dict) else seq(aliases)
    _record(u,"repair","repair_event",outcome,"repair","",choices,refs,after=after,
            ai_status="repair_response",origin="model_and_local")

@_guard
def local_error(report, exc, stage):
    from .claim_evidence import collect_units
    units = collect_units(report)
    issues = getattr(exc,"issues",None) or [{"field":getattr(exc,"field",""),"code":getattr(exc,"code","unknown"),
                                             "classification":"unknown"}]
    for issue in issues:
        field = code(issue.get("field"))
        picked = next((u for u in units if u["id"]==field),None)
        group = [u for u in units if u["group"]==field]
        if picked is None and group:
            picked={"id":field,"group":field,"text":" ".join(u["text"] for u in group),
                    "source_keys":list(dict.fromkeys(k for u in group for k in u["source_keys"]))}
        _record(picked or {"id":field},stage,"local_error",issue.get("code"),
                issue.get("classification"),issue.get("detail", ""),origin="local_validation")

def observation_rows(operation):
    out=[]
    for w in seq(obj(operation.get("source_quality")).get("warnings")):
        if not isinstance(w,dict) or w.get("code")=="source_language_group_missing":
            continue
        out.append({"field":code(w.get("field")),"stage":code(w.get("stage")), "status":"quality_warning",
                    "reason_code":code(w.get("code")),"classification":"observation","origin":"code",
                    "action_taken":code(w.get("action")),"source_keys":[code(w["source_key"])] if w.get("source_key") else []})
    if operation.get("status") in ("failed","cancelled","timed_out"):
        out.append({"field":code(operation.get("failure_field")),"stage":code(operation.get("failure_stage")),
                    "status":"operation_failure","reason_code":code(operation.get("reason_code")),
                    "classification":"operation","origin":"code","source_keys":[],"at":operation.get("decision_at_utc")})
    return out

def _public_event(row):
    # Projection, not a blacklist. No raw reviewer prose or original snippets.
    public_fields={"field","group","claim","context","after_text","stage","status","reason_code",
                   "classification","origin","model","ai_status","ai_reason","ai_kind","source_keys",
                   "at","sources","case_id","ordinal","repeat_count","action_taken","claim_sha256","snapshot_sha256","snapshot_phase"}
    out={k:v for k,v in row.items() if k in public_fields}
    evidence=obj(row.get("evidence"))
    out["evidence"]={k:v for k,v in evidence.items() if k!="passage_previews"}
    out["evidence"]["passage_previews"]=[{k:v for k,v in item.items() if k!="excerpt"}
                                          for item in seq(evidence.get("passage_previews"))]
    out["private_detail_available"]=bool(row.get("private_detail") or row.get("private_ai_detail"))
    return out

def build_packet(operation, snapshot, events, *, private=False):
    run_id=code(str(operation.get("run_id") or "local"))
    attempt=code(str(operation.get("run_attempt") or "1"))
    # Deduplicate repeated identical evidence decisions; retain changed versions.
    unique={}
    for ordinal,row in enumerate(events[:MAX_EVENTS]+observation_rows(operation),1):
        data={k:v for k,v in row.items() if k!="at"}
        case_id=digest([run_id,attempt,data])[:24]
        if case_id in unique:
            unique[case_id]["repeat_count"]+=1
            continue
        unique[case_id]={**row,"case_id":case_id,"ordinal":ordinal,"repeat_count":1}
    rejected=[x for x in unique.values() if x["status"]!="supported"]
    # Stable deterministic non-error control sample; sample from observed
    # supported decisions only, not unverified or not-applicable rows.
    controls=sorted((x for x in unique.values() if x["status"]=="supported"),
                    key=lambda x: digest([run_id,x["field"],x.get("claim")]))[:MAX_CONTROLS]
    rows=sorted(rejected+controls,key=lambda x:x["ordinal"])
    packet_id=digest([SCHEMA,run_id,attempt,[r["case_id"] for r in rows],
                      digest(snapshot.get("body",""))])
    return {"schema":SCHEMA,"packet_id":packet_id,"run_id":run_id,"run_attempt":attempt,
            "target_date":txt(operation.get("selected_date"),30),"title":txt(operation.get("topic"),300),
            "status":code(operation.get("status")),"stage":code(operation.get("failure_stage")),"source_sha":code(operation.get("source_sha")),
            "tokens":obj(obj(operation.get("api_usage")).get("totals")).get("total_tokens"),
            "capture_mode":"private" if private else "public_metadata",
            "control_count":len(controls),"trace_events":len(events),"trace_limit_reached":len(events)>MAX_EVENTS,
            "cases":rows if private else [_public_event(row) for row in rows]}

def render_html(packet, snapshot):
    template=Path(__file__).with_name("human_review_template.html").read_text(encoding="utf-8")
    safe_json=json.dumps(packet,ensure_ascii=False).replace("<","\\u003c").replace(">","\\u003e").replace("&","\\u0026")
    body=snapshot.get("body") or "<p>실제 초안 미생성 또는 보존되지 않음.</p>"
    # Substitute only fixed template markers, never evaluate imported data.
    return re.sub(r"__PACKET_JSON__|__REPORT_BODY__",lambda m: safe_json if m.group()=="__PACKET_JSON__" else body,template)

def finalize(folder, operation, *, certificate=""):
    folder=Path(folder)
    operation=obj(operation)
    if not operation or operation.get("status")=="skipped":
        return False
    snapshot=read_json(folder/"snapshot.json",{})
    trace=read_trace(folder/"human-review-trace.jsonl")
    public=build_packet(operation,snapshot,trace)
    truncated=(folder/"human-review-truncated").exists()
    public["trace_limit_reached"] |= truncated
    out=folder/"human-review-public"
    out.mkdir(parents=True, exist_ok=True)
    # Raw detailed data NEVER goes into public upload dir. Recipient certificate
    # is public only; private key does not belong in GitHub Actions.
    private=build_packet(operation,snapshot,trace,private=True)
    private["trace_limit_reached"] |= truncated
    local=folder/"human-review-private"
    atomic(local/"manifest.json",json.dumps(private,ensure_ascii=False,indent=2))
    atomic(local/"review.html",render_html(private,snapshot))
    public["private_encrypted"]=False
    (out/"review-private.cms").unlink(missing_ok=True)
    if certificate:
        cert=folder/"recipient.pem"
        atomic(cert,certificate)
        encrypted=out/"review-private.cms"
        temporary=folder/"review-private.cms.tmp"
        # AES-GCM authenticated CMS with recipient cert.
        try:
            import zipfile
            archive=folder/"review-private.zip"
            with zipfile.ZipFile(archive,"w",compression=zipfile.ZIP_DEFLATED) as z:
                for name in ("manifest.json","review.html"):
                    z.write(local/name,name)
            subprocess.run(["openssl","cms","-encrypt","-binary","-aes-256-gcm","-in",str(archive),
                            "-outform","DER","-out",str(temporary),str(cert)],
                           check=True,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=25)
            temporary.replace(encrypted)
            public["private_encrypted"]=True
        except (OSError,subprocess.SubprocessError):
            temporary.unlink(missing_ok=True)
            print("Private review encryption unavailable; only public metadata exported.")
    atomic(out/"manifest.json",json.dumps(public,ensure_ascii=False,indent=2))
    atomic(out/"review.html",render_html(public,snapshot))
    return True

def main():
    p=argparse.ArgumentParser()
    p.add_argument("folder",type=Path);p.add_argument("operation",type=Path)
    a=p.parse_args()
    finalize(a.folder,read_json(a.operation,{}),certificate=os.getenv("HUMAN_REVIEW_RECIPIENT_CERT",""))

if __name__=="__main__":
    main()
