"""Budgeted, loss-aware source qualification views; never replace the original evidence."""
from __future__ import annotations

from collections import Counter
import json
import re

from .source_documents import GAP, TOPIC_SECTIONS, SOURCE_KINDS, select_verified_documents

PREVIEW_CHARS = 4800
MAX_EXPANDED_DOCUMENTS = 2
BIBLIOGRAPHY = frozenset({
    "citation_title", "citation_author", "citation_journal_title", "citation_doi",
    "citation_publication_date", "citation_date", "dc.title", "dc.creator", "dc.publisher", "dc.date",
    "og:title", "og:site_name", "page_title", "pdf_title", "pdf_author", "author",
    "article:author", "article:published_time",
})
REASONS = frozenset({"accepted", "insufficient_excerpt", "unrelated", "unverified_identity",
                     "nondocument", "unsupported", "duplicate", "other"})


def preview_text(text: str, topic: str, title: str, limit: int = PREVIEW_CHARS) -> str:
    """Exact nonoverlapping windows: opening, evidence headings, topic matches, closing.

    The preview is only a qualification view. All original document text stays attached
    to its hash downstream. Gaps remain explicit; no text is synthesized.
    """
    if len(text) <= limit:
        return text
    # Prefer evidence-bearing headings throughout the document, not just its opening.
    intervals = [(0, 1500), (max(0, len(text) - 650), len(text))]
    cues = list(TOPIC_SECTIONS.finditer(text))
    # One window per distinct section label when available, prioritizing later evidence.
    found = set()
    for match in cues:
        name = match.group().casefold()
        if name in found or match.start() < 1500 or match.start() >= len(text)-650:
            continue
        found.add(name)
        intervals.append((max(0, match.start()-100), min(len(text), match.start()+430)))
        if len(intervals) >= 6:
            break
    terms = set(re.findall(r"[^\W\d_]{4,}", (topic + " " + title).casefold(), re.UNICODE))
    terms -= {"with", "from", "that", "this", "about", "study", "research", "report", "journal", "what", "which"}
    if terms:
        blocks = [(sum(word in text[i:i+750].casefold() for word in terms), i)
                  for i in range(1500, max(1500, len(text)-650), 700)]
        for score, start in sorted(blocks, key=lambda pair: (-pair[0], pair[1])):
            if score and all(start + 700 <= lo or start >= hi for lo, hi in intervals):
                intervals.append((start, min(len(text), start + 680)))
                if len(intervals) >= 7:
                    break
    # Humanities, journalism and official records may lack academic section headings.
    # Fill otherwise-unused space from interior locations rather than judging opening/tail alone.
    for fraction in (0.35, 0.65, 0.2, 0.8, 0.5):
        start = int(len(text) * fraction)
        if len(intervals) >= 7:
            break
        if all(start + 580 <= lo or start >= hi for lo, hi in intervals):
            intervals.append((start, min(len(text), start + 580)))
    merged = []
    for lo, hi in sorted(intervals):
        if merged and lo <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(hi, merged[-1][1]))
        else:
            merged.append((lo, hi))
    # Preserve the ending window; trim only interior windows to fit.
    head = merged[0]
    tail = merged[-1] if len(merged) > 1 and merged[-1][1] == len(text) else None
    pieces = [text[head[0]:head[1]]]
    remaining = limit-len(pieces[0])-(len(GAP)+tail[1]-tail[0] if tail else 0)
    for lo, hi in merged[1:-1] if tail else merged[1:]:
        size = min(hi-lo, remaining-len(GAP))
        if size <= 0:
            break
        pieces.append(text[lo:lo+size])
        remaining -= size+len(GAP)
    if tail:
        pieces.append(text[tail[0]:tail[1]])
    return GAP.join(pieces)[:limit]


def assessment_views(documents: list[dict], topic: str, *, expanded: bool = False) -> tuple[list[dict], list[dict]]:
    """Return validator views (full metadata) and a compact LLM JSON payload."""
    views, payload = [], []
    for index, original in enumerate(documents):
        body = original["document_text"]
        excerpt = body if expanded else preview_text(body, topic, original["title"])
        view = {**original, "document_text": excerpt}
        views.append(view)
        metadata = {k: [str(v)[:300] for v in values[:4 if k in {"citation_author", "dc.creator"} else 2]]
                    for k, values in original.get("document_metadata", {}).items()
                    if k in BIBLIOGRAPHY and isinstance(values, list)}
        doi = original.get("doi_check", {})
        payload.append({
            "index": index, "url": original["url"], "title": original["title"],
            "document_url": original.get("document_url", original["url"]),
            "document_metadata": metadata,
            "doi_check": {k: doi[k] for k in ("status", "doi", "title", "journal", "publisher") if k in doi},
            "document_text": excerpt, "partial_view": excerpt != body,
        })
    return views, payload


def qualify_assessment(documents: list[dict], views: list[dict], verdict: dict) -> tuple[list[dict], list[dict], dict]:
    """Validate anchors against the shown text, then restore the original full evidence.

    Model omissions, duplicate decisions and invented anchors are never accepted.
    Only explicitly insufficient or invalid/missing assessments are considered for expansion.
    """
    rows = verdict.get("sources", [])
    by_index, duplicates = {}, set()
    for row in rows if isinstance(rows, list) else []:
        if not isinstance(row, dict):
            continue
        i = row.get("index")
        if type(i) is not int or not 0 <= i < len(documents):
            continue
        if i in by_index:
            duplicates.add(i)
        by_index[i] = row
    selected, uncertain, reasons = [], [], Counter()
    for i, (original, view) in enumerate(zip(documents, views)):
        row = by_index.get(i)
        if i in duplicates or row is None:
            reason = "ambiguous_or_missing_decision"
        elif row.get("kind") in SOURCE_KINDS and row.get("reason") == "accepted":
            # Reindex this individual document for the existing deterministic gate.
            result = select_verified_documents([view], {"sources": [{**row, "index": 0}]},
                                               require_complete=False)
            if result:
                accepted = result[0]
                # The assessor sees a compact view, so map its exact anchor to the
                # complete extracted original before persisting coordinates.
                anchor = view["document_text"][accepted["qualification_anchor_start"]:accepted["qualification_anchor_end"]]
                start = original["document_text"].find(anchor)
                if start >= 0:
                    selected.append({**{k: v for k, v in original.items() if k not in {"summary", "case_hint"}},
                                     **{k: accepted[k] for k in ("kind", "publisher", "scope", "anchor_sha256", "case_evidence")},
                                     "qualification_anchor_start": start, "qualification_anchor_end": start+len(anchor)})
                    reasons["accepted"] += 1
                    continue
            reason = "invalid_title_publisher_scope_or_anchor"
        elif row.get("kind") == "needs_more" and row.get("reason") == "insufficient_excerpt":
            reason = "insufficient_excerpt"
        elif row.get("kind") == "reject" and row.get("reason") in REASONS - {"accepted", "insufficient_excerpt"}:
            reason = row["reason"]
        else:
            reason = "invalid_decision"
        reasons[reason] += 1
        if view["document_text"] != original["document_text"] and reason in {
                "insufficient_excerpt", "invalid_title_publisher_scope_or_anchor",
                "ambiguous_or_missing_decision", "invalid_decision"}:
            uncertain.append(original)
    return selected, uncertain, dict(reasons)


def json_size(items) -> int:
    return len(json.dumps(items, ensure_ascii=False).encode("utf-8"))
