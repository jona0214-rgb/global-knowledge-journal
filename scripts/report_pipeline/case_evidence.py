"""Case-role qualification is independent of document/source type.

The model classifies actual excerpts; this module enforces same-case groups,
independent origin for secondary corroboration, and consistent downstream selection.
Semantic review of the actual case and claims is still mandatory.
"""
from __future__ import annotations

import re
import unicodedata
from .document_identity import org_key, valid_record
from urllib.parse import urlsplit

PRIMARY = frozenset({"primary_research", "official_report", "primary_document",
                     "firsthand_reporting", "primary_media"})
SECONDARY = frozenset({"scholarly_review", "authoritative_reference", "professional_explainer",
                       "editorial_report", "reference_work", "documentary_transcript"})
CASE_POLICY = ("Section 04 must use the prequalified same identifiable real case. Prefer a firsthand "
               "case record, otherwise cite TWO independent credible secondary case accounts with "
               "traceable independent evidence origins and corroborating central facts. Same press release, "
               "syndication or circular attribution is not independence. Never treat secondary accounts as "
               "original measurements, technical methods or causal findings: use original evidence for such "
               "claims or omit/qualify them. Verify actual actor, target/place, time or unique record, and executed action. "
               "An actual_record proof permits describing the documented implementation/artifact/event only; an observed_record "
               "proof adds observed status/result, and research_record adds original methods and results. No source role or "
               "profile licenses any numerical, causal, comparative, technical or outcome assertion without its own original passage. "
               "If no outcome is documented, explain the actual design/action, purpose and limits; do not invent its effect.")

def case_profile(doc):
    """Writer/reviewer cue only; the exact proof and final claims remain authoritative."""
    if doc.get("case_evidence",{}).get("role","context")=="context":return "context"
    proof=doc.get("case_review_proof",{})
    if proof.get("version")==3 and proof.get("profile")=="actual_record":return "actual_record"
    if proof.get("version")==2:
        return "research_record" if doc.get("kind")=="primary_research" else "observed_record"
    return "legacy_case"

def norm(s):
    return " ".join(re.findall(r"[^\W_]+", unicodedata.normalize("NFKC", s).casefold()))

def valid_case(case, kind):
    if not isinstance(case, dict) or set(case) != {"role", "name", "origin"}:
        return False
    role, name, origin = case["role"], case["name"], case["origin"]
    if not all(isinstance(v, str) and len(v) <= 160 and not any(c in v for c in "\r\n\x00")
               for v in (role, name, origin)):
        return False
    if role == "context":
        return name == origin == ""
    return bool(norm(name) and norm(origin)) and (
        (role == "firsthand" and kind in PRIMARY) or (role == "secondary" and kind in SECONDARY))

def empty_case():
    return {"role": "context", "name": "", "origin": ""}

def domain(d):
    host = (urlsplit(d.get("document_url") or d["url"]).hostname or "").casefold()
    labels = host.split(".")
    n = 3 if len(labels) >= 3 and len(labels[-1]) == 2 and labels[-2] in {"co","ac","gov","org","com","net"} else 2
    return ".".join(labels[-n:])

def case_groups(docs):
    grouped = {}
    for d in docs:
        c = d.get("case_evidence")
        if valid_case(c, d.get("kind")) and c["role"] != "context":
            if c["role"]=="firsthand" and any(valid_record(r) and r["role"]=="article_origin" and
                    org_key(r["name"])!=org_key(d.get("publisher","")) for r in d.get("source_origins",[])):
                continue
            grouped.setdefault(norm(c["name"]), []).append(d)
    return grouped

def independent_origin(a,b):
    """Explicit whole-article attribution prevents mirror/repost corroboration."""
    def origins(d):
        return {org_key(r["name"]) for r in d.get("source_origins",[]) if valid_record(r) and r["role"]=="article_origin"}
    ao,bo=origins(a),origins(b)
    # If either account republishes the other's origin/publisher, or they share
    # an explicit article source, they are not independent evidence.
    ap={org_key(a.get("publisher","")),org_key(a["case_evidence"]["origin"])}-{""}
    bp={org_key(b.get("publisher","")),org_key(b["case_evidence"]["origin"])}-{""}
    return not (ao&bo or ao&bp or bo&ap)


def qualified_case(docs):
    """Return the required supporting originals; prefer A across every group."""
    groups = case_groups(docs)
    for group in groups.values():
        for d in group:
            if d["case_evidence"]["role"] == "firsthand":
                return [d]
    for group in groups.values():
        for i, d in enumerate(group):
            for e in group[i+1:]:
                if (norm(d["case_evidence"]["origin"]) != norm(e["case_evidence"]["origin"])
                        and org_key(d.get("publisher","")) != org_key(e.get("publisher",""))
                        and domain(d) != domain(e)
                        and d.get("document_sha256") != e.get("document_sha256")
                        and independent_origin(d,e)):
                    return [d, e]
    return []

def case_candidates(docs):
    return [group[0]["case_evidence"]["name"] for group in case_groups(docs).values()][:4]

def has_case(docs):
    return bool(qualified_case(docs))
