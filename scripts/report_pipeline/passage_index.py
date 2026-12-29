"""Code-owned immutable passage IDs for planning and semantic review.

IDs address exact contiguous slices of *retrieved* original text, not model
summaries. Never join across an extraction gap or approximate a missing ID.
"""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
import re

from .source_documents import GAP
from .case_evidence import qualified_case, has_case
from .provisional_case import enabled as provisional_case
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
                "kind": doc.get("kind", ""), "case_evidence": doc.get("case_evidence", {}), "source_origins": doc.get("source_origins", []), "document_metadata": metadata,
                "partial_view": len(passages) != len(self.by_source[key]),
                "extract_gap_count": len(fragments)-1,
                "context_only_short_fragments": [f.strip() for f in fragments if 0 < len(f.strip()) < MIN_PASSAGE]
                    if not compact else [],
                "passages": [[p.id, p.text] for p in passages],
            }
            shown.update(p.id for p in passages)
        return result, shown


def plan_schema() -> dict:
    link = {"type": "object", "additionalProperties": False,
            "properties": {"source_key": {"type": "string"}, "passage_id": {"type": "string"}},
            "required": ["source_key", "passage_id"]}
    field = {"type": "object", "additionalProperties": False,
             "properties": {"focus": {"type": "string"},
                            "anchors": {"type": "array", "items": link}},
             "required": ["focus", "anchors"]}
    return {"type": "object", "additionalProperties": False,
            "properties": {"fields": {"type": "object", "additionalProperties": False,
                                      "properties": {k: field for k in PLAN_FIELDS}, "required": list(PLAN_FIELDS)}},
            "required": ["fields"]}


def validate_plan(plan, index: PassageIndex, shown: set[str]) -> dict:
    fields = plan.get("fields") if isinstance(plan, dict) else None
    if not isinstance(fields, dict) or set(fields) != set(PLAN_FIELDS):
        raise ReviewResponseError("plan_field_coverage")
    used = set()
    for field, item in fields.items():
        if (not isinstance(item, dict) or not isinstance(item.get("focus"), str)
                or not item["focus"].strip() or len(item["focus"]) > 1200
                or not isinstance(item.get("anchors"), list) or not 1 <= len(item["anchors"]) <= 8):
            raise ReviewResponseError("plan_missing_focus_or_anchors", field)
        field_keys = set()
        seen = set()
        for link in item["anchors"]:
            if not isinstance(link, dict) or not isinstance(link.get("source_key"), str):
                raise ReviewResponseError("plan_anchor_shape", field)
            key = link["source_key"]
            p = index.resolve(key, link.get("passage_id"), field=field, allowed_ids=shown)
            if p.id in seen:
                raise ReviewResponseError("plan_duplicate_anchor", field, key)
            seen.add(p.id)
            field_keys.add(key)
        if field == "04" and not provisional_case() and not has_case([index.documents[k] for k in field_keys]):
            raise ReviewResponseError("plan_no_direct_case", field)
        if field == "quotation" and len(field_keys) != 1:
            raise ReviewResponseError("plan_quotation_source_count", field)
        used.update(field_keys)
    if used != set(index.documents):
        raise ReviewResponseError("plan_source_coverage")
    return plan


def writer_packet(documents: list[dict]) -> dict:
    """Keep exact full extracted originals, trim non-evidence metadata and duplicate summaries."""
    return {f"source_{i}": {
        "url": doc["url"], "title": doc["title"], "publisher": doc.get("publisher", ""),
        "kind": doc.get("kind", ""), "case_evidence": doc.get("case_evidence", {}), "source_origins": doc.get("source_origins", []), "document_text": doc["document_text"],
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
    expected = {s["id"]: set(s.get("source_keys", [])) for s in report.get("sections", [])}
    expected["quotation"] = {key for key, doc in index.documents.items()
                             if doc["url"] == report.get("quotation", {}).get("source_url")}
    for field, keys in expected.items():
        if not keys:
            raise UnsupportedEvidenceError(f"원고 출처 연결 누락: {field}", code="draft_source_missing", field=field)
    if "04" in expected and not provisional_case() and not has_case([index.documents[k] for k in expected["04"] if k in index.documents]):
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
    if {key for _, key in covered} != set(index.documents):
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
