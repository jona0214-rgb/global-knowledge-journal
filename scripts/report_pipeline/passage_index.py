"""Code-owned immutable passage IDs for planning and semantic review.

IDs address exact contiguous slices of *retrieved* original text, not model
summaries. Never join across an extraction gap or approximate a missing ID.
"""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
import re

from .source_documents import GAP
from .case_evidence import qualified_case, has_case, case_profile
from .source_evidence import EvidenceError
from .source_assessment import BIBLIOGRAPHY, preview_text

SECTION_IDS = ("01", "02", "03", "03-1", "03-2", "03-3", "03-4", "03-5", "04", "05", "06")
PLAN_FIELDS = (*SECTION_IDS, "quotation")
MAX_PASSAGE = 240
MIN_PASSAGE = 45
OVERLAP = 65


class ReviewResponseError(EvidenceError):
    """Malformed or incomplete reviewer output; retry the review, not the draft."""
    def __init__(self, code: str, field: str = "", source_key: str = ""):
        # Only controlled identifiers; no document passages or model text in logs.
        safe = lambda s: str(s)[:80] if re.fullmatch(r"[A-Za-z0-9_.-]{1,80}", str(s)) else ""
        self.code, self.field, self.source_key = safe(code), safe(field), safe(source_key)
        super().__init__(f"{self.code} field={self.field or '-'} source={self.source_key or '-'}")


class UnsupportedEvidenceError(EvidenceError):
    """Evidence review found a substantive issue. Fail closed pending draft repair."""
    def __init__(self, message: str, *, code="unsupported_evidence", field="", source_key=""):
        self.code, self.field, self.source_key = code, field, source_key
        super().__init__(message)


def sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class Passage:
    id: str
    source_key: str
    start: int
    end: int
    text: str
    sha256: str


def _windows(text: str):
    """Overlapping word-boundary slices, no cross-gap passage."""
    cursor = 0
    for segment in text.split(GAP.strip()):
        start = cursor
        end = cursor + len(segment)
        cursor = end + len(GAP.strip())
        while start < end and text[start].isspace():
            start += 1
        while end > start and text[end - 1].isspace():
            end -= 1
        if end - start < MIN_PASSAGE:
            continue
        while start < end:
            stop = min(end, start + MAX_PASSAGE)
            if stop < end:
                boundary = text.rfind(" ", max(start + MIN_PASSAGE, stop - 35), stop)
                if boundary > start:
                    stop = boundary
            yield start, stop
            if stop == end:
                break
            if end - stop < MIN_PASSAGE:
                tail = max(start + 1, end - MAX_PASSAGE)
                yield tail, end
                break
            start = max(start + 1, stop - OVERLAP)
            # Avoid starting mid-word where feasible.
            if start > 0 and not text[start-1].isspace() and not text[start].isspace():
                boundary = text.find(" ", start, min(end, start + 30))
                if boundary != -1:
                    start = boundary + 1
            while start < end and text[start].isspace():
                start += 1
            if end - start < MIN_PASSAGE:
                break


class PassageIndex:
    def __init__(self, documents: list[dict]):
        self.documents = {f"source_{i}": d for i, d in enumerate(documents, 1)}
        self.by_id = {}
        self.by_source = {}
        for key, doc in self.documents.items():
            text = doc.get("document_text", "")
            if not isinstance(text, str) or not text:
                raise EvidenceError(f"원문 근거 누락: {key}")
            passages = []
            for lo, hi in _windows(text):
                while lo < hi and text[lo].isspace():
                    lo += 1
                while hi > lo and text[hi-1].isspace():
                    hi -= 1
                snippet = text[lo:hi]
                if not MIN_PASSAGE <= len(snippet) <= MAX_PASSAGE or GAP.strip() in snippet:
                    continue
                h = sha(snippet)
                pid = f"{key}.{lo}.{h[:10]}"
                p = Passage(pid, key, lo, hi, snippet, h)
                self.by_id[pid] = p
                passages.append(p)
            if not passages:
                raise EvidenceError(f"인덱싱 가능한 원문 근거 누락: {key}")
            self.by_source[key] = passages

    def resolve(self, source_key: str, passage_id: str, *, field: str = "",
                allowed_ids: set[str] | None = None) -> Passage:
        if not isinstance(passage_id, str) or passage_id not in self.by_id:
            raise ReviewResponseError("unknown_passage_id", field, source_key)
        p = self.by_id[passage_id]
        if p.source_key != source_key:
            raise ReviewResponseError("passage_source_mismatch", field, source_key)
        if allowed_ids is not None and passage_id not in allowed_ids:
            raise ReviewResponseError("passage_not_in_review_input", field, source_key)
        doc = self.documents[source_key]
        if doc["document_text"][p.start:p.end] != p.text or sha(p.text) != p.sha256:
            raise EvidenceError(f"원문 인덱스 무결성 오류: {source_key}")
        return p

    def packet(self, *, keys=None, topic: str = "", compact=False):
        """Full index for final verification; exact bounded views for planning."""
        result, shown = {}, set()
        for key, doc in self.documents.items():
            if keys is not None and key not in keys:
                continue
            passages = self.by_source[key]
            if compact:
                preview = preview_text(doc["document_text"], topic, doc["title"])
                pieces = preview.split(GAP)
                passages = [p for p in passages if any(p.text in piece for piece in pieces)]
                if not passages:
                    passages = self.by_source[key][:1]
            metadata = {k: values for k, values in doc.get("document_metadata", {}).items()
                        if k in BIBLIOGRAPHY}
            text = doc["document_text"]
            fragments = text.split(GAP.strip())
            result[key] = {
                "title": doc["title"], "url": doc["url"], "publisher": doc.get("publisher", ""),
                "kind": doc.get("kind", ""), "case_evidence": doc.get("case_evidence", {}), "case_profile":case_profile(doc), "source_origins": doc.get("source_origins", []), "document_metadata": metadata,
                "partial_view": len(passages) != len(self.by_source[key]),
                "extract_gap_count": len(fragments)-1,
                "context_only_short_fragments": [f.strip() for f in fragments if 0 < len(f.strip()) < MIN_PASSAGE]
                    if not compact else [],
                "passages": [[p.id, p.text] for p in passages],
            }
            shown.update(p.id for p in passages)
        return result, shown


PLAN_MIN_SOURCE_COVERAGE = 4
PLAN_MIN_FIELDS = (len(PLAN_FIELDS)*4+4)//5  # ceil(80%): 10 of 12
PLAN_REQUIRED_FIELDS = {"04", "quotation"}

class PassageChoices:
    """Request-local short IDs closed over exactly the passages shown.
    Decode to the immutable original source key and passage ID solely in code.
    """
    def __init__(self, index: PassageIndex, packet: dict):
        self.index=index
        self.packet={}
        self.lookup={}
        self.defs={}
        serial=0
        for key,doc in packet.items():
            aliases=[]
            for pid,t in doc["passages"]:
                p=index.resolve(key,pid)
                if p.text!=t:raise ReviewResponseError("choice_original_mismatch",source_key=key)
                serial+=1
                alias=f"p{serial}"
                self.lookup[alias]=(key,pid)
                aliases.append([alias,t])
            if not aliases:raise ReviewResponseError("choice_empty_source",source_key=key)
            self.packet[key]={**doc,"passages":aliases}
            self.defs[key+"_passages"]={"type":"string","enum":[a for a,_ in aliases]}
        self.shown={pid for _,pid in self.lookup.values()}

    def options(self,keys=None):
        refs=[{"$ref":"#/$defs/"+key+"_passages"} for key in self.packet
              if keys is None or key in keys]
        if not refs:raise ReviewResponseError("choice_no_allowed_source")
        return refs[0] if len(refs)==1 else {"anyOf":refs}

    def resolve(self,alias,field=""):
        if not isinstance(alias,str) or alias not in self.lookup:
            raise ReviewResponseError("unknown_passage_id",field)
        key,pid=self.lookup[alias]
        return self.index.resolve(key,pid,field=field,allowed_ids=self.shown)

    def links(self,aliases,field=""):
        if not isinstance(aliases,list) or not 1<=len(aliases)<=8:
            raise ReviewResponseError("plan_missing_focus_or_anchors",field)
        result=[];seen=set()
        for alias in aliases:
            p=self.resolve(alias,field)
            if p.id in seen:continue
            seen.add(p.id)
            result.append({"source_key":p.source_key,"passage_id":p.id})
        return result

def strict_object(properties):
    return {"type":"object","additionalProperties":False,"properties":properties,"required":list(properties)}

def plan_schema(choices: PassageChoices, fields=PLAN_FIELDS):
    field={"focus":{"type":"string"},"passage_ids":{"type":"array","items":choices.options()}}
    return {**strict_object({"fields":strict_object({k:strict_object(field) for k in fields})}),
            "$defs":choices.defs}

def validate_plan_field(field,item,index: PassageIndex,shown: set[str]):
    if (not isinstance(item,dict) or not isinstance(item.get("focus"),str)
            or not item["focus"].strip() or len(item["focus"])>1200
            or not isinstance(item.get("anchors"),list) or not 1<=len(item["anchors"])<=8):
        raise ReviewResponseError("plan_missing_focus_or_anchors",field)
    field_keys=set();seen=set()
    for link in item["anchors"]:
        if not isinstance(link,dict):
            raise ReviewResponseError("plan_anchor_shape",field)
        key=link.get("source_key")
        p=index.resolve(key,link.get("passage_id"),field=field,allowed_ids=shown)
        if p.id in seen:raise ReviewResponseError("plan_duplicate_anchor",field)
        seen.add(p.id);field_keys.add(key)
    if field=="04" and not has_case([index.documents[k] for k in field_keys]):
        raise ReviewResponseError("plan_no_direct_case",field)
    if field=="quotation" and len(field_keys)!=1:
        raise ReviewResponseError("plan_quotation_source_count",field)
    return field_keys

def plan_sources(fields):
    return {link["source_key"] for item in fields.values() for link in item["anchors"]}

def decode_plan_fields(value,choices: PassageChoices,fields=PLAN_FIELDS):
    """Keep independently valid fields; return only invalid/missing field codes.
    No default passage may be fabricated to fill a missing source/field.
    """
    rows=value.get("fields",{}) if isinstance(value,dict) else {}
    if not isinstance(rows,dict):rows={}
    good={};bad={}
    for field in fields:
        row=rows.get(field)
        try:
            if not isinstance(row,dict) or set(row)!={"focus","passage_ids"}:
                raise ReviewResponseError("plan_field_shape",field)
            item={"focus":row["focus"],"anchors":choices.links(row["passage_ids"],field)}
            validate_plan_field(field,item,choices.index,choices.shown)
            good[field]=item
        except ReviewResponseError as exc:
            bad[field]=exc.code
    return good,bad

def validate_plan(plan,index: PassageIndex,shown: set[str]) -> dict:
    fields=plan.get("fields") if isinstance(plan,dict) else None
    if not isinstance(fields,dict) or not set(fields)<=set(PLAN_FIELDS) or len(fields)<PLAN_MIN_FIELDS:
        raise ReviewResponseError("plan_field_coverage")
    if not PLAN_REQUIRED_FIELDS<=set(fields):
        raise ReviewResponseError("plan_required_field_missing")
    used=set()
    for field,item in fields.items():
        used.update(validate_plan_field(field,item,index,shown))
    # Planning is not publication: the writer still receives all six verified
    # originals and final claim/section verification still covers all six.
    # Do not force a weak citation into an outline merely to fill a quota.
    if len(used)<min(PLAN_MIN_SOURCE_COVERAGE,len(index.documents)):
        raise ReviewResponseError("plan_source_coverage")
    return plan

def whole_choice_schema(choices: PassageChoices,report: dict):
    fields=[s["id"] for s in report["sections"]]+["quotation"]
    issue=strict_object({"field":{"type":"string"},"source_key":{"type":"string","enum":["",*choices.packet]},
        "code":{"type":"string","enum":["unsupported_claim","wrong_number","wrong_source","overstated_causality",
                  "translation_mismatch","missing_evidence","other"]},"detail":{"type":"string"}})
    anchor=strict_object({"field":{"type":"string","enum":fields},"passage_id":choices.options()})
    return {**strict_object({"passed":{"type":"boolean"},"issues":{"type":"array","items":issue},
                            "anchors":{"type":"array","items":anchor}}),"$defs":choices.defs}

def decode_whole_choices(value,choices: PassageChoices):
    if not isinstance(value,dict) or type(value.get("passed")) is not bool or not isinstance(value.get("issues"),list):
        raise ReviewResponseError("whole_result_shape")
    # Preserve substantive rejections; never repair them into a pass.
    if not value["passed"] or value["issues"]:return value
    if not isinstance(value.get("anchors"),list):raise ReviewResponseError("whole_anchors_missing")
    anchors=[];seen=set()
    for row in value["anchors"]:
        if not isinstance(row,dict) or set(row)!={"field","passage_id"} or not isinstance(row["field"],str):
            raise ReviewResponseError("whole_anchor_shape")
        p=choices.resolve(row["passage_id"],row["field"])
        key=(row["field"],p.id)
        if key in seen:continue
        seen.add(key)
        anchors.append({"field":row["field"],"source_key":p.source_key,"passage_id":p.id})
    return {**value,"anchors":anchors}

def claim_choice_schema(choices: PassageChoices,units):
    # Keyed by exact code-owned claim IDs: no duplicate or omitted list rows;
    # each claim is limited to the original sources already assigned to it.
    fields={}
    for unit in units:
        options=choices.options(set(unit["source_keys"]))
        fields[unit["id"]]=strict_object({
            "kind":{"type":"string","enum":["fact","interpretation","hypothesis","nonclaim"]},
            "supported":{"type":"boolean"},"issue":{"type":"string"},
            "passage_ids":{"type":"array","items":options}})
    return {**strict_object({"claims":strict_object(fields)}),"$defs":choices.defs}

def decode_claim_choices(value,choices: PassageChoices,units):
    rows=value.get("claims") if isinstance(value,dict) else None
    if not isinstance(rows,dict) or set(rows)!={u["id"] for u in units}:
        raise ReviewResponseError("claim_id_missing_or_extra")
    resolved=[]
    for u in units:
        uid=u["id"];row=rows[uid]
        if not isinstance(row,dict) or set(row)!={"kind","supported","issue","passage_ids"}:
            raise ReviewResponseError("claim_result_shape",uid)
        if not isinstance(row["passage_ids"],list):raise ReviewResponseError("claim_anchors_shape",uid)
        if type(row["supported"]) is not bool or not isinstance(row["issue"],str):
            raise ReviewResponseError("claim_result_shape",uid)
        # Substantive unsupported claims must remain substantive failures.
        if not row["supported"] or row["issue"]:
            raise UnsupportedEvidenceError(f"주장 {uid} 미검증: {row['issue'][:300]}",code="claim_unsupported",field=uid)
        links=[];seen=set()
        for alias in row["passage_ids"]:
            p=choices.resolve(alias,uid)
            if p.source_key not in u["source_keys"]:
                raise ReviewResponseError("claim_source_not_allowed",uid,p.source_key)
            if p.id in seen:continue
            seen.add(p.id)
            # The verifier confirms the entire unit against the selected
            # passages collectively. The code binds the actual unit text,
            # not a substring copied back by the model.
            links.append({"source_key":p.source_key,"assertion":u["text"],"passage_id":p.id})
        resolved.append({"id":uid,"kind":row["kind"],"supported":row["supported"],"issue":row["issue"],"anchors":links})
    return {"claims":resolved}

def writer_packet(documents: list[dict]) -> dict:
    """Keep exact full extracted originals, trim non-evidence metadata and duplicate summaries."""
    return {f"source_{i}": {
        "url": doc["url"], "title": doc["title"], "publisher": doc.get("publisher", ""),
        "kind": doc.get("kind", ""), "case_evidence": doc.get("case_evidence", {}), "case_profile":case_profile(doc), "source_origins": doc.get("source_origins", []), "document_text": doc["document_text"],
        "document_metadata": {k: v for k, v in doc.get("document_metadata", {}).items() if k in BIBLIOGRAPHY},
        "doi_check": {k: v for k, v in doc.get("doi_check", {}).items() if k in ("doi", "status")},
    } for i, doc in enumerate(documents, 1)}


def resolve_whole_verdict(report: dict, index: PassageIndex, value, shown: set[str]) -> dict:
    """Validate ID references and reconstruct the legacy exact-passage audit input."""
    if not isinstance(value, dict) or type(value.get("passed")) is not bool or not isinstance(value.get("issues"), list):
        raise ReviewResponseError("whole_result_shape")
    if not value["passed"] or value["issues"]:
        details = " / ".join(str(issue.get("detail", ""))[:500] if isinstance(issue, dict) else str(issue)[:500]
                             for issue in value["issues"][:12])
        first = value["issues"][0] if value["issues"] else {}
        first = first if isinstance(first, dict) else {}
        safe = lambda val: str(val)[:80] if re.fullmatch(r"[A-Za-z0-9_.-]{1,80}", str(val)) else ""
        raise UnsupportedEvidenceError("출처 근거 검증 실패: " + (details or "검토 결과가 승인되지 않았습니다."),
            code=safe(first.get("code")) or "whole_semantic_rejection",
            field=safe(first.get("field")), source_key=safe(first.get("source_key")))
    from .source_observation import case_omitted
    expected = {s["id"]: set(s.get("source_keys", [])) for s in report.get("sections", []) if not case_omitted(report,s)}
    expected["quotation"] = {key for key, doc in index.documents.items()
                             if doc["url"] == report.get("quotation", {}).get("source_url")}
    for field, keys in expected.items():
        if not keys:
            raise UnsupportedEvidenceError(f"원고 출처 연결 누락: {field}", code="draft_source_missing", field=field)
    from .source_observation import enabled
    if not enabled() and "04" in expected and not has_case([index.documents[k] for k in expected["04"] if k in index.documents]):
        raise UnsupportedEvidenceError("원고 검증된 실제 사례 근거 누락: 04", code="draft_case_direct_source_missing", field="04")
    if not isinstance(value.get("anchors"), list):
        raise ReviewResponseError("whole_anchors_missing")
    anchors, covered = [], set()
    for row in value["anchors"]:
        if not isinstance(row, dict):
            raise ReviewResponseError("whole_anchor_shape")
        field, key = row.get("field"), row.get("source_key")
        if not isinstance(field, str) or not isinstance(key, str) or field not in expected or key not in expected[field]:
            raise ReviewResponseError("whole_field_source_mismatch", field, key)
        p = index.resolve(key, row.get("passage_id"), field=field, allowed_ids=shown)
        anchors.append({"field": field, "source_key": key, "passage": p.text,
                        "passage_id": p.id, "start": p.start, "end": p.end})
        covered.add((field, key))
    for field, keys in expected.items():
        for key in sorted(keys):
            if (field, key) not in covered:
                raise ReviewResponseError("whole_pair_missing", field, key)
    if not enabled() and {key for _, key in covered} != set(index.documents):
        raise UnsupportedEvidenceError("원고 선정 출처 6개 사용 기준 미충족", code="draft_source_coverage")
    return {"passed": True, "issues": [], "anchors": anchors}


def resolve_claim_verdict(units: list[dict], index: PassageIndex, value, shown: set[str]) -> dict:
    by_id = {u["id"]: u for u in units}
    if not isinstance(value, dict) or not isinstance(value.get("claims"), list):
        raise ReviewResponseError("claim_result_shape")
    resolved, seen = [], set()
    for row in value["claims"]:
        if not isinstance(row, dict) or not isinstance(row.get("id"), str):
            raise ReviewResponseError("claim_id_shape")
        uid = row["id"]
        if uid not in by_id or uid in seen:
            raise ReviewResponseError("claim_id_unknown_or_duplicate", uid)
        seen.add(uid)
        unit = by_id[uid]
        if type(row.get("supported")) is not bool or not isinstance(row.get("issue"), str):
            raise ReviewResponseError("claim_result_shape", uid)
        if not row["supported"] or row["issue"]:
            raise UnsupportedEvidenceError(f"주장 {uid} 미검증: {row['issue'][:300]}", code="claim_unsupported", field=uid)
        if not isinstance(row.get("anchors"), list):
            raise ReviewResponseError("claim_anchors_shape", uid)
        anchors = []
        for link in row["anchors"]:
            if not isinstance(link, dict):
                raise ReviewResponseError("claim_anchor_shape", uid)
            key, assertion = link.get("source_key"), link.get("assertion")
            if not isinstance(key, str) or key not in unit["source_keys"]:
                raise ReviewResponseError("claim_source_not_allowed", uid, key)
            if not isinstance(assertion, str) or not assertion.strip() or " ".join(assertion.split()) not in unit["text"]:
                raise ReviewResponseError("claim_assertion_not_in_unit", uid, key)
            p = index.resolve(key, link.get("passage_id"), field=uid, allowed_ids=shown)
            anchors.append({"source_key": key, "assertion": assertion, "passage": p.text,
                            "passage_id": p.id, "start": p.start, "end": p.end})
        resolved.append({**row, "anchors": anchors})
    for uid in by_id:
        if uid not in seen:
            raise ReviewResponseError("claim_id_missing", uid)
    return {"claims": resolved}
