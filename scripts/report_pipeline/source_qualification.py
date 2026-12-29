"""Deterministic source suitability evidence binding and bounded recovery.

The assessor selects IDs, never copies source passages, controls offsets, or
decides the bibliographic identity of a document with verified metadata.
"""
from __future__ import annotations

from collections import Counter
import re
import hashlib
import unicodedata

from .case_evidence import empty_case, valid_case
from .text_integrity import usable_text
from .passage_index import PassageIndex, ReviewResponseError
from .source_assessment import BIBLIOGRAPHY, PREVIEW_CHARS, REASONS, preview_text
from .source_documents import GAP, SOURCE_KINDS, resolve_document_title
from .document_identity import metadata_records, publisher_proof, source_origins, make_record, org_key, body_publisher_is_explicit

RECOVERY_CHARS = 12000
EXTRA_CHARS = 1800
MAX_RECOVERY_DOCS = 4
DUPLICATE = "__duplicate_json_key__"
ROW_FIELDS={"decision","kind","publisher","publisher_identity_id","publisher_passage_id","scope","evidence_passage_id","case_evidence","case_passage_id","reason"}


def unique_object(pairs):
    """JSON pairs hook: invalidate a duplicated key, not unrelated valid rows."""
    result = {}
    for key, value in pairs:
        result[key] = {DUPLICATE: True} if key in result else value
    return result


def _has_dup(value):
    if isinstance(value, dict):
        return DUPLICATE in value or any(_has_dup(v) for v in value.values())
    if isinstance(value, list):
        return any(_has_dup(v) for v in value)
    return False


def norm(text):
    return " ".join(re.findall(r"[^\W_]+", unicodedata.normalize("NFKC", text).casefold()))


def sane(value, limit=500):
    return (usable_text(value) and len(value) <= limit
            and not any(c in value for c in "\r\n\x00<>"))


def metadata_value(values):
    if isinstance(values, str):
        values = [values]
    return next((x.strip() for x in values if sane(x)),"") if isinstance(values,list) else ""


def locked_publisher(doc):
    proof,error=publisher_proof(doc)
    return proof["name"] if proof and not error else ""


def _compatible_titles(a,b):
    na,nb=norm(a),norm(b)
    if not na or not nb:
        return False
    if na==nb or na in nb or nb in na:
        return True
    wa,wb=set(na.split()),set(nb.split())
    return len(wa & wb)/min(len(wa),len(wb)) >= 0.5


def title_identity(doc):
    """Prefer the retrieved title, not the search label; fail on strong conflicting identities."""
    meta, doi=doc.get("document_metadata",{}),doc.get("doi_check",{})
    citation=metadata_value(meta.get("citation_title"))
    crossref=metadata_value(doi.get("title"))
    if citation and crossref and not _compatible_titles(citation,crossref):
        return "", "title_identity_conflict"
    try:
        authoritative=resolve_document_title({"title":""},meta,doi)
    except ValueError:
        authoritative=""
    if authoritative:
        heading=metadata_value(meta.get("identity_heading"))
        if authoritative==heading and norm(heading) not in norm(doc["document_text"]):
            return "", "title_heading_not_in_original"
        return authoritative, ""
    title=doc.get("title","")
    if sane(title) and norm(title) and norm(title) in norm(doc["document_text"]):
        try:
            if resolve_document_title({"title":title},meta,doi)==title:
                return title, ""
        except ValueError:
            pass
    return "", "title_not_verified_in_original"


def qualification_schema(keys):
    """One required property per code-owned document ID, no array-index ambiguity."""
    string={"type":"string"}
    case={"type":"object","additionalProperties":False,"properties":{
        "role":{"type":"string","enum":["context","firsthand","secondary","needs_more"]},
        "name":string,"origin":string}, "required":["role","name","origin"]}
    props={
        "decision":{"type":"string","enum":["accept","reject","needs_more"]},
        "kind":{"type":"string","enum":sorted(SOURCE_KINDS|{"unknown"})},
        "publisher":string,"publisher_identity_id":string,"publisher_passage_id":string,"scope":string,
        "evidence_passage_id":string,"case_evidence":case,"case_passage_id":string,
        "reason":{"type":"string","enum":sorted(REASONS)},
    }
    row={"type":"object","additionalProperties":False,"properties":props,"required":list(props)}
    return {"type":"object","additionalProperties":False,"properties":{
        "sources":{"type":"object","additionalProperties":False,
                   "properties":{key:{"$ref":"#/$defs/decision"} for key in keys},"required":list(keys)}},
            "required":["sources"],"$defs":{"decision":row}}


class QualificationIndex:
    def __init__(self, documents, topic):
        self.index=PassageIndex(documents)
        self.documents=self.index.documents
        self.topic=topic
        self.compact={}
        self.alias_by_passage={}
        self.passage_by_alias={}
        for key,doc in self.documents.items():
            ordinal=key.removeprefix("source_")
            for i,p in enumerate(self.index.by_source[key],1):
                alias=f"q{ordinal}p{i}"
                self.alias_by_passage[p.id]=alias
                self.passage_by_alias[alias]=p.id
            preview=preview_text(doc["document_text"],topic+" "+str(doc.get("case_hint",""))[:150],doc["title"])
            pieces=preview.split(GAP)
            candidates=[p for p in self.index.by_source[key] if any(p.text in part for part in pieces)]
            if not candidates:
                candidates=self.index.by_source[key][:1]
            self.compact[key]=self._bounded(candidates,PREVIEW_CHARS)

    @staticmethod
    def _bounded(candidates, budget):
        selected=[]
        total=0
        for p in candidates:
            if total+len(p.text)>budget:
                continue
            # Avoid resending near-identical overlapping windows where possible.
            if any(p.start >= q.start and p.end <= q.end for q in selected):
                continue
            selected.append(p)
            total+=len(p.text)
        return selected

    def extra(self,key):
        existing={p.id for p in self.compact[key]}
        used=self.compact[key]
        d=self.documents[key]
        words={w for w in norm(self.topic+" "+d["title"]).split() if len(w)>=3}
        def rank(p):
            normalized=norm(p.text)
            score=sum(w in normalized for w in words)
            evidence=bool(re.search(r"\b(?:result|results|method|study|project|monitoring|report|observed|data|limitations?)\b|결과|사업|사례|한계",p.text,re.I))
            return (-score,-int(evidence),p.start)
        # Prefer genuinely new passages, not overlap-only variants of shown text.
        candidates=[p for p in self.index.by_source[key] if p.id not in existing
                    and all(min(p.end,q.end)-max(p.start,q.start)<min(len(p.text),len(q.text))*0.5 for q in used)]
        return self._bounded(sorted(candidates,key=rank),EXTRA_CHARS)

    def packet(self,keys=None, *, expansion_keys=(), prior_errors=None):
        keys=list(self.documents if keys is None else keys)
        result,shown={},set()
        for key in keys:
            d=self.documents[key]
            passages=self.compact[key]
            if key in expansion_keys:
                passages=sorted(passages+self.extra(key), key=lambda p:p.start)
            metadata={k:[str(v)[:240] for v in values[:2]]
                      for k,values in d.get("document_metadata",{}).items()
                      if k in BIBLIOGRAPHY and isinstance(values,list)}
            doi=d.get("doi_check",{})
            title,title_error=title_identity(d)
            proof,publisher_error=publisher_proof(d)
            identity=[{"identity_id":key+"."+r["id"],"name":r["name"],"role":r["role"],"method":r["method"]}
                      for r in metadata_records(d)]
            result[key]={"title":title or d["title"],"title_status":title_error or "verified",
                "url":d["url"],"publisher":proof["name"] if proof else "",
                "publisher_status":publisher_error or ("verified" if proof else "body_evidence_needed"),
                "publisher_identity_id":key+"."+proof["id"] if proof else "",
                "identity_evidence":identity,"metadata":metadata,
                "doi_check":{k:doi[k] for k in ("status","doi","title","journal","publisher") if k in doi},
                "partial_view":len(passages)!=len(self.index.by_source[key]),
                "passages":[[self.alias_by_passage[p.id],p.text] for p in passages]}
            if d.get("case_hint"):
                result[key]["unverified_case_search_hint"]=str(d["case_hint"])[:150]
            if prior_errors and key in prior_errors:
                result[key]["previous_error"]=prior_errors[key]
            shown.update(self.alias_by_passage[p.id] for p in passages)
        return result,shown

    def _resolve(self,key,pid,shown):
        if not isinstance(pid,str) or pid not in self.passage_by_alias:
            return None,"unknown_passage_id"
        if pid not in shown:
            return None,"passage_not_in_review_input"
        try:
            # Alias is only a short request token; it resolves to the full
            # code-owned source/offset/hash ID and exact original independently.
            return self.index.resolve(key,self.passage_by_alias[pid]), ""
        except ReviewResponseError as exc:
            return None, exc.code

    def evaluate(self,packet,shown,verdict):
        """Return accepted rows, recoverable deficits, reason counters."""
        rows=verdict.get("sources",{}) if isinstance(verdict,dict) else {}
        if not isinstance(rows,dict) or DUPLICATE in rows:
            rows={}
        accepted, pending, reasons={}, {}, Counter()
        self.last_diagnostics={}
        if isinstance(rows,dict):
            reasons["unexpected_document_id"]+=len(set(rows)-set(packet))
            if not reasons["unexpected_document_id"]:
                del reasons["unexpected_document_id"]
        for key in packet:
            row=rows.get(key)
            doc=self.documents[key]
            def fail(reason, recovery=None):
                reasons[reason]+=1
                self.last_diagnostics.setdefault(key,[]).append(reason)
                if recovery:
                    pending[key]=(reason,recovery)
            if row is None:
                fail("missing_document_decision","repair");continue
            if not isinstance(row,dict) or DUPLICATE in row or _has_dup({k:v for k,v in row.items() if k not in {"case_evidence","case_passage_id"}}):
                fail("duplicate_or_invalid_document_decision","repair");continue
            core_fields=ROW_FIELDS-{"case_evidence","case_passage_id"}
            if not core_fields.issubset(row) or set(row)-ROW_FIELDS:
                fail("invalid_decision_fields","repair");continue
            decision,kind,reason=row["decision"],row["kind"],row["reason"]
            if decision=="reject" and isinstance(reason,str) and reason in REASONS-{"accepted","insufficient_excerpt"}:
                fail("rejected_"+reason);continue
            if decision=="needs_more" and reason=="insufficient_excerpt":
                if self.extra(key):
                    fail("insufficient_excerpt","expand")
                else:
                    fail("insufficient_original_extract")
                continue
            if decision!="accept" or reason!="accepted" or not isinstance(kind,str) or kind not in SOURCE_KINDS:
                self.last_diagnostics.setdefault(key,[]).append("invalid_decision" if decision!="accept" else "invalid_reason" if reason!="accepted" else "invalid_kind")
                fail("invalid_decision_or_kind","repair");continue
            if doc.get("doi_check",{}).get("status") not in {"no_doi_found","crossref_no_linked_adverse_update"}:
                fail("doi_status_unverified");continue
            if hashlib.sha256(doc["document_text"].encode()).hexdigest()!=doc.get("document_sha256"):
                fail("original_digest_mismatch");continue
            title,title_error=title_identity(doc)
            if title_error:
                fail(title_error);continue
            if not isinstance(row["scope"],str) or not row["scope"].strip() or len(row["scope"])>1000 or "\x00" in row["scope"]:
                fail("invalid_scope","repair");continue
            core,err=self._resolve(key,row["evidence_passage_id"],shown)
            if err:
                fail("evidence_"+err,"repair");continue
            if doc.get("discovery_title") and doc["discovery_title"]!=title:
                reasons["title_resolved_from_original_metadata"]+=1
            proof,publisher_error=publisher_proof(doc)
            if publisher_error:
                fail(publisher_error);continue
            publisher=proof["name"] if proof else ""
            if publisher:
                # The actual source's unique verified identity wins over model
                # text/ID. Never promote an unverified model-provided identity.
                if row["publisher"]!=publisher:
                    reasons["publisher_locked_to_metadata"]+=1
                if row["publisher_identity_id"] not in ("", key+"."+proof["id"]):
                    reasons["publisher_identity_model_mismatch"]+=1
            else:
                if row["publisher_identity_id"]:
                    fail("unverified_publisher_identity_id","repair");continue
                publisher=row["publisher"]
                if not sane(publisher,120):
                    fail("publisher_not_identified","expand" if self.extra(key) else None);continue
                pub,err=self._resolve(key,row["publisher_passage_id"],shown)
                if err:
                    fail("publisher_"+err,"repair");continue
                if not body_publisher_is_explicit(publisher,pub.text):
                    fail("publisher_not_in_original_passage","expand" if self.extra(key) else None);continue
                proof=make_record(publisher,"publisher","body_publisher_passage")
                if not proof:
                    fail("publisher_not_identified");continue
            origins=source_origins(doc)
            # General source eligibility and case role are separate. A bad case
            # claim cannot count as case evidence, but a valid core is retained.
            case=row.get("case_evidence")
            case_pid=row.get("case_passage_id")
            case_anchor=core
            case_problem=""
            if not {"case_evidence","case_passage_id"}.issubset(row):
                case_problem="case_fields_missing"
            elif not valid_case(case,kind):
                case_problem=("case_insufficient_excerpt" if isinstance(case,dict) and
                              case.get("role")=="needs_more" else "invalid_case_role_or_identity")
            elif case["role"]=="firsthand" and any(r["role"]=="article_origin" and org_key(r["name"])!=org_key(publisher) for r in origins):
                case_problem="case_origin_republished"
            elif case["role"]!="context":
                case_anchor,err=self._resolve(key,case_pid,shown)
                if err:
                    case_problem="case_"+err
            elif case_pid:
                case_problem="context_has_case_anchor"
            if case_problem:
                case,case_anchor=empty_case(),core
                fail(case_problem,None if case_problem=="case_origin_republished" else "case_expand" if case_problem=="case_insufficient_excerpt" and self.extra(key) else "case_repair")
            accepted[key]={**{k:v for k,v in doc.items() if k not in {"summary","case_hint","discovery_title"}},
                "title":title,"kind":kind,"publisher":publisher,"publisher_identity":proof,"source_origins":origins,
                "scope":row["scope"],"case_evidence":case,
                "core_anchor_sha256":core.sha256,"core_anchor_start":core.start,"core_anchor_end":core.end,
                "anchor_sha256":case_anchor.sha256, "qualification_anchor_start":case_anchor.start,
                "qualification_anchor_end":case_anchor.end}
            reasons["accepted_context_pending_case" if case_problem else "accepted"]+=1
            self.last_diagnostics.setdefault(key,[]).append("accepted_context_pending_case" if case_problem else "accepted")
        return accepted,pending,dict(reasons)

    def recovery_packet(self,pending,*,need_source,need_case,remaining_expansions,remaining_chars):
        keys=[];expanded=[];cost=0
        # Core format repair first when count is missing. Then true case gaps.
        items=sorted(pending.items(),key=lambda kv:(kv[1][1].startswith("case") if need_source else not kv[1][1].startswith("case"),kv[1][1].endswith("expand")))
        for key,(_,mode) in items:
            is_case=mode.startswith("case")
            if is_case and not need_case:
                continue
            if not is_case and not (need_source or need_case):
                continue
            want_expand=mode.endswith("expand")
            if want_expand and (len(expanded)>=remaining_expansions or not self.extra(key)):
                continue
            per=sum(len(p.text) for p in self.compact[key])+(sum(len(p.text) for p in self.extra(key)) if want_expand else 0)
            if len(keys)>=MAX_RECOVERY_DOCS or cost+per>remaining_chars:
                continue
            keys.append(key);cost+=per
            if want_expand:
                expanded.append(key)
        packet,shown=self.packet(keys,expansion_keys=expanded,prior_errors={k:v[0] for k,v in pending.items()})
        return packet,shown,len(expanded),cost
