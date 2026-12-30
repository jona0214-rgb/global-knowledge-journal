"""Source-level usage planning and deterministic draft citation preflight.

Qualification, case proof, full semantic and individual claim gates are not
weakened. A planned link is a routing hint, not a verified textual claim.
"""
from __future__ import annotations

from copy import deepcopy
import hashlib

from .passage_index import (PassageIndex, PassageChoices, PLAN_FIELDS, SECTION_IDS,
                            UnsupportedEvidenceError, ReviewResponseError, strict_object)
from .case_evidence import has_case, qualified_case
from .source_documents import unique_documents
from .source_search_policy import language_counts
from .text_integrity import source_language_group, foreign_group
from .source_evidence import EvidenceError
from .document_identity import verify_publisher_proof
from .case_reassessment import proof_valid

GENERAL_FIELDS=tuple(f for f in SECTION_IDS if f!="04")
MAX_USAGE_CALLS=2
MAX_LOCAL_USAGE_PATCHES=2
MAX_REPLACEMENT_CANDIDATES=2


def derive_usage(plan,index):
    """Choose a code-owned field and exact anchor(s) for each already-planned source."""
    candidates={}
    for field,item in plan.get("fields",{}).items():
        for link in item.get("anchors",[]):
            key=link["source_key"];p=index.resolve(key,link["passage_id"],field=field)
            row=candidates.setdefault(key,{}).setdefault(field,{"field":field,"passage_ids":[],
                         "purpose":str(item.get("focus",""))[:1200]})
            if p.id not in row["passage_ids"]:row["passage_ids"].append(p.id)
    result={}
    for key,fields in candidates.items():
        role=index.documents[key].get("case_evidence",{}).get("role")
        if role in {"firsthand","secondary"} and "04" in fields:
            chosen="04"
        else:
            chosen=next((f for f in GENERAL_FIELDS if f in fields),next(iter(fields)))
        result[key]=fields[chosen]
    return result


def quotation_key(plan):
    keys={a["source_key"] for a in plan.get("fields",{}).get("quotation",{}).get("anchors",[])}
    return next(iter(keys)) if len(keys)==1 else None


def validate_usage(usage,index):
    if set(usage)!=set(index.documents):
        missing=sorted(set(index.documents)-set(usage))
        error=UnsupportedEvidenceError("출처별 작성 근거 계획 누락",code="source_usage_plan_missing",source_key=missing[0] if missing else "")
        error.issues=[{"source_key":key,"code":"source_usage_plan_missing","field":""} for key in missing]
        raise error
    for key,row in usage.items():
        if row["field"] not in PLAN_FIELDS or not row["purpose"].strip() or not row["passage_ids"]:
            raise UnsupportedEvidenceError("출처 사용 계획 형식 오류",code="source_usage_plan_invalid",source_key=key)
        for pid in row["passage_ids"]:index.resolve(key,pid,field=row["field"])
    return usage


REF_SLOTS=("required_ref","optional_ref_1","optional_ref_2","optional_ref_3")


def reference_properties(choices,key):
    """One actual alias is mandatory; three nullable extra slots are bounded
    by structure rather than relying on model compliance with array length."""
    options=choices.options({key})
    return {REF_SLOTS[0]:options, **{slot:{"anyOf":[deepcopy(options),{"type":"null"}]}
                                      for slot in REF_SLOTS[1:]}}


def decode_reference_slots(row,choices,key,field="",prefix="source_usage"):
    if any(slot not in row for slot in REF_SLOTS):
        raise ReviewResponseError(prefix+"_ref_missing",field,key)
    if row[REF_SLOTS[0]] is None:
        raise ReviewResponseError(prefix+"_required_ref_missing",field,key)
    ids=[]
    for slot in REF_SLOTS:
        alias=row[slot]
        if alias is None:continue
        if not isinstance(alias,str) or not alias.strip():
            raise ReviewResponseError(prefix+"_ref_type",field,key)
        try:p=choices.resolve(alias,field)
        except ReviewResponseError as exc:
            raise ReviewResponseError(prefix+"_ref_unknown",field,key) from exc
        if p.source_key!=key:
            raise ReviewResponseError(prefix+"_wrong_source",field,key)
        if p.id not in ids:ids.append(p.id)
    return ids


def usage_assignments_schema(choices,keys):
    fields={}
    for key in keys:
        fields[key]={"anyOf":[
            strict_object({"decision":{"type":"string","enum":["use"]},"field":{"type":"string","enum":list(GENERAL_FIELDS)},
                           "purpose":{"type":"string"},**reference_properties(choices,key)}),
            strict_object({"decision":{"type":"string","enum":["not_suitable"]},"reason":{"type":"string"}})
        ]}
    return strict_object(fields)


def usage_schema(choices,keys):
    return {**strict_object({"assignments":usage_assignments_schema(choices,keys)}),"$defs":choices.defs}


def decode_usage(value,choices,keys):
    rows=value.get("assignments",{}) if isinstance(value,dict) else {}
    if not isinstance(rows,dict):rows={}
    good={};bad={}
    fields={"decision","field","purpose",*REF_SLOTS}
    for key in keys:
        row=rows.get(key)
        try:
            if not isinstance(row,dict):
                raise ReviewResponseError("source_usage_row_missing",source_key=key)
            if row.get("decision")=="not_suitable":
                if set(row)!={"decision","reason"} or not isinstance(row["reason"],str) or not row["reason"].strip():
                    raise ReviewResponseError("source_usage_reason_missing",source_key=key)
                bad[key]="source_usage_not_suitable";continue
            if row.get("decision")!="use":
                raise ReviewResponseError("source_usage_decision_invalid",source_key=key)
            if "passage_ids" in row:
                count=row["passage_ids"]
                raise ReviewResponseError("source_usage_ref_count" if isinstance(count,list) and len(count)>4
                                          else "source_usage_legacy_shape",source_key=key)
            if any(slot not in row for slot in REF_SLOTS):
                raise ReviewResponseError("source_usage_ref_missing",source_key=key)
            if set(row)!=fields:
                raise ReviewResponseError("source_usage_row_shape",source_key=key)
            if row["field"] not in GENERAL_FIELDS:
                raise ReviewResponseError("source_usage_field_invalid",source_key=key)
            if not isinstance(row["purpose"],str) or not row["purpose"].strip():
                raise ReviewResponseError("source_usage_purpose_missing",source_key=key)
            ids=decode_reference_slots(row,choices,key,row["field"])
            good[key]={"field":row["field"],"purpose":row["purpose"][:1200],"passage_ids":ids}
        except (ReviewResponseError,KeyError,TypeError,ValueError) as exc:
            bad[key]=getattr(exc,"code","source_usage_row_shape")
    return good,bad


def replacement_candidates(evidence,pool,key,excluded):
    """Only existing independently qualified context originals; no new search,
    no removal of direct case sources, preserve slot and all other documents."""
    pos=int(key.split("_")[1])-1
    old=evidence[pos]
    if old.get("case_evidence",{}).get("role")!="context":return []
    used={d["url"] for d in evidence}|set(excluded)
    group=source_language_group(old)
    candidates=[]
    for doc in pool:
        if (doc.get("url") in used or doc.get("case_evidence",{}).get("role")!="context"
                or not doc.get("publisher_identity") or not doc.get("document_text")):
            continue
        if (hashlib.sha256(doc["document_text"].encode()).hexdigest()!=doc.get("document_sha256")
                or not verify_publisher_proof(doc,doc["publisher_identity"],doc.get("publisher",""))
                or not proof_valid(doc.get("case_review_proof",{}),doc.get("kind"),doc.get("case_evidence",{}),
                     doc["document_text"],require_specific=True,publisher_identity=doc["publisher_identity"],metadata=doc.get("document_metadata",{}))):
            continue
        trial=list(evidence);trial[pos]=doc
        if len(unique_documents(trial))==6 and has_case(trial):
            candidates.append(doc)
    return sorted(candidates,key=lambda d:(source_language_group(d)!=group,
        foreign_group(source_language_group(d))!=foreign_group(group),d["url"]))


def draft_coverage(report,index):
    occurrences={key:[] for key in index.documents}
    invalid=[]
    fields={}
    for section in report.get("sections",[]):
        field=section.get("id")
        keys=section.get("source_keys")
        if (field not in SECTION_IDS or field in fields or not isinstance(keys,list)
                or not keys or any(not isinstance(k,str) or k not in occurrences for k in keys)):
            invalid.append(str(field or "unknown"));continue
        fields[field]=list(dict.fromkeys(keys))
        for key in fields[field]:occurrences[key].append(field)
    q=report.get("quotation",{})
    qkeys=[key for key,doc in index.documents.items() if doc["url"]==q.get("source_url")]
    if len(qkeys)!=1:invalid.append("quotation")
    else:occurrences[qkeys[0]].append("quotation")
    missing=sorted(k for k,v in occurrences.items() if not v)
    case_keys=fields.get("04",[])
    case_ready=has_case([index.documents[k] for k in case_keys])
    if not case_ready and "04" not in fields:invalid.append("04")
    return {"selected":len(index.documents),"used":len(occurrences)-len(missing),
            "missing_sources":missing,"invalid_fields":sorted(set(invalid)),
            "case_ready":case_ready,"source_fields":occurrences}


def coverage_error(coverage,code="draft_source_coverage",usage=None):
    missing=coverage["missing_sources"];invalid=coverage["invalid_fields"]
    issues=[{"field":(usage or {}).get(key,{}).get("field",""),"source_key":key,"code":code} for key in missing]
    issues.extend({"field":field,"source_key":"","code":"draft_source_invalid_field"} for field in invalid)
    if not coverage["case_ready"]:issues.append({"field":"04","source_key":"","code":"draft_case_direct_source_missing"})
    first=issues[0] if issues else {}
    error=UnsupportedEvidenceError("원고 출처 연결 미충족",code=code,field=first.get("field",""),source_key=first.get("source_key",""))
    error.issues=issues
    return error


def require_draft_coverage(report,index):
    c=draft_coverage(report,index)
    if c["missing_sources"] or c["invalid_fields"] or not c["case_ready"]:
        raise coverage_error(c)
    return c


def coverage_tasks(report,index,usage):
    c=draft_coverage(report,index)
    if c["invalid_fields"]:raise coverage_error(c,usage=usage)
    tasks=[]
    # Safeguard previously established direct case as well as global use.
    if not c["case_ready"]:
        case_keys=[key for key,doc in index.documents.items() if doc in qualified_case(list(index.documents.values()))]
        for key in case_keys:
            if "04" not in c["source_fields"][key]:
                tasks.append((key,"04"))
    for key in c["missing_sources"]:
        if key not in {k for k,f in tasks}:
            tasks.append((key,usage[key]["field"]))
    if len(tasks)>MAX_LOCAL_USAGE_PATCHES or any(field not in SECTION_IDS for _,field in tasks):
        raise coverage_error(c,usage=usage)
    return tasks


def local_patch_schema(choices,key,paragraph_count):
    return {"anyOf":[
        strict_object({"action":{"type":"string","enum":["attach","append"]},
          "paragraph_index":{"type":"integer","enum":list(range(paragraph_count))},
          **reference_properties(choices,key),
          "assertion":{"type":"string"},"addition":{"type":"string"}}),
        strict_object({"action":{"type":"string","enum":["unusable"]},"reason":{"type":"string"}})]}


def normalize(text):
    return " ".join(str(text).split())


def apply_usage_patch(report,index,key,field,value,choices):
    """Code may add only the designated source to one intended section.
    Existing paragraph text is immutable; an append must include an exact
    supported assertion. Independent semantic gates remain mandatory."""
    def fail(code):
        e=UnsupportedEvidenceError("출처 부분 연결 복구 실패",code=code,source_key=key,field=field)
        e.issues=[{"source_key":key,"field":field,"code":code}]
        raise e
    if not isinstance(value,dict) or value.get("action") not in {"attach","append"}:
        fail("source_usage_patch_unusable")
    if set(value)!={"action","paragraph_index","assertion","addition",*REF_SLOTS}:fail("source_usage_patch_shape")
    result=deepcopy(report)
    section=next((s for s in result["sections"] if s["id"]==field),None)
    pos=value["paragraph_index"]
    if (not section or type(pos) is not int or not 0<=pos<len(section["body"])
            or not isinstance(value["assertion"],str) or not isinstance(value["addition"],str)):
        fail("source_usage_patch_shape")
    try:decode_reference_slots(value,choices,key,field,prefix="source_usage_patch")
    except ReviewResponseError as exc:fail(exc.code)
    old=section["body"][pos];assertion=normalize(value["assertion"]);addition=normalize(value["addition"])
    from .editorial_quality import slot_text_issues
    if addition and (issues:=slot_text_issues(f"section.{field}.{pos}",addition)):
        fail(issues[0])
    if len(assertion)<8:fail("source_usage_patch_assertion_missing")
    if value["action"]=="attach":
        if addition or assertion not in normalize(old):fail("source_usage_patch_assertion_missing")
    else:
        if not addition or len(addition)>400 or assertion not in addition or addition in normalize(old):
            fail("source_usage_patch_assertion_missing")
        section["body"][pos]=old.rstrip()+" "+addition
    if key not in section["source_keys"]:section["source_keys"].append(key)
    result.pop("_claim_audit",None);result.pop("claim_citations",None)
    return result
