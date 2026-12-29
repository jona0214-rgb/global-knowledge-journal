"""Evidence extracted from hosted web-search citations, not model-written URLs."""
from __future__ import annotations

import re
from urllib.parse import urlsplit, urlunsplit


class EvidenceError(ValueError):
    """A draft cannot be published with the available evidence."""


def canonical_url(url: str) -> str:
    if not isinstance(url, str) or any(c.isspace() or c in '<>"\'' for c in url):
        return ""
    try:
        parts = urlsplit(url)
        if parts.scheme not in {"http", "https"} or not parts.hostname or parts.username or parts.password:
            return ""
        return urlunsplit((parts.scheme, parts.netloc.lower(), parts.path.rstrip("/") or "/", parts.query, ""))
    except (ValueError, TypeError):
        return ""


def get_value(obj, key, default=None):
    return obj.get(key, default) if isinstance(obj, dict) else getattr(obj, key, default)


def discover_candidates(response, *, limit: int = 30) -> tuple[list[dict], dict]:
    """Discover URLs from trusted tool metadata only; no prose-format gate.

    Neither annotations nor consulted URLs establish factual support. Every candidate
    must pass independent original-document retrieval and qualification before use.
    """
    output = get_value(response, "output", []) or []
    completed = [item for item in output if get_value(item, "type") == "web_search_call"
                 and get_value(item, "status") == "completed"]
    if get_value(response, "status") != "completed" or not completed:
        raise EvidenceError("완료된 웹 검색 결과가 없습니다.")
    stats = {"completed_search_calls": len(completed), "raw_annotations": 0,
             "raw_tool_urls": 0, "invalid_urls": 0, "duplicate_urls": 0,
             "missing_titles": 0}
    results = {}

    def add(url, title, origin, summary="", case_hint=""):
        key = canonical_url(url)
        if not key or urlsplit(key).scheme != "https":
            stats["invalid_urls"] += 1
            return
        if not isinstance(title, str) or any(c in title for c in "<>\r\n"):
            title = ""
        title = title.strip()
        if key in results:
            stats["duplicate_urls"] += 1
            if case_hint and not results[key].get("case_hint"):
                results[key]["case_hint"] = case_hint
            if title and not results[key]["title"]:
                results[key]["title"] = title
            return
        results[key] = {"url": url, "title": title, "discovery": origin}
        if summary:
            results[key]["summary"] = summary
        if case_hint:
            results[key]["case_hint"] = case_hint

    for item in output:
        if get_value(item, "type") != "message":
            continue
        for part in get_value(item, "content", []) or []:
            if get_value(part, "type") != "output_text":
                continue
            text = get_value(part, "text", "") or ""
            annotations = [a for a in get_value(part, "annotations", []) or []
                           if get_value(a, "type") == "url_citation"]
            for annotation in annotations:
                stats["raw_annotations"] += 1
                start, stop = get_value(annotation, "start_index"), get_value(annotation, "end_index")
                # Optional search summary is diagnostic context only, never evidence.
                summary = ""
                if isinstance(start, int) and isinstance(stop, int) and 0 <= start <= stop <= len(text):
                    lo = text.rfind("\n", 0, start) + 1
                    hi = text.find("\n", stop)
                    if hi < 0:
                        hi = len(text)
                    summary = text[lo:hi].strip()[:3000]
                # Optional annotated case label is a routing hint only, never evidence.
                # No label requirement: even unlabelled/consulted URLs stay eligible.
                match = re.match(r"^\s*(?:[-*]\s*)?CASE:\s*([^|\r\n]{3,160})\s*\|", summary, re.I)
                hint = match.group(1).strip() if match else ""
                add(get_value(annotation, "url", ""), get_value(annotation, "title", ""),
                    "url_citation", summary, hint)
    for item in completed:
        action = get_value(item, "action")
        if get_value(action, "type") != "search":
            continue
        for source in get_value(action, "sources", []) or []:
            if get_value(source, "type") != "url":
                continue
            stats["raw_tool_urls"] += 1
            add(get_value(source, "url", ""), "", "web_search_sources")
    stats["unique_candidates"] = len(results)
    stats["missing_titles"] = sum(not d["title"] for d in results.values())
    stats["returned_candidates"] = min(limit, len(results))
    return list(results.values())[:limit], stats


def extract_evidence(response, count: int = 6, *, limit: int | None = None) -> list[dict]:
    candidates, _ = discover_candidates(response, limit=limit or count)
    if len(candidates) < count:
        raise EvidenceError(f"독립된 웹 검색 출처 후보 {len(candidates)}개: 최소 {count}개 필요.")
    return candidates

def validate_source_bindings(report: dict, evidence: list[dict]) -> None:
    """Enforce provenance deterministically even if model schema is bypassed."""
    if len(evidence) != 6:
        raise EvidenceError("웹 검색 근거 6개가 모두 필요합니다.")
    sources = report.get("sources", [])
    if len(sources) != len(evidence):
        raise EvidenceError("보고서 출처 수와 검색 근거 수가 다릅니다.")
    known = {canonical_url(item["url"]): item for item in evidence}
    if "" in known or len(known) != 6:
        raise EvidenceError("검색 근거 URL이 중복되었거나 잘못되었습니다.")
    for index, (source, item) in enumerate(zip(sources, evidence), 1):
        if source.get("url") != item["url"] or source.get("title") != item["title"]:
            raise EvidenceError(f"source_{index}의 URL 또는 제목이 실제 검색 인용과 일치하지 않습니다.")
        if item.get("publisher") and source.get("publisher") != item["publisher"]:
            raise EvidenceError(f"source_{index}의 발행처가 확인된 원문과 다릅니다.")
    quote = report.get("quotation", {})
    if quote.get("kind") != "paraphrase":
        raise EvidenceError("자동 검색 요약에서는 원문 그대로의 직접 인용을 확인할 수 없습니다. 출처 요약으로 작성하세요.")
    source = known.get(canonical_url(quote.get("source_url", "")))
    if not source or quote.get("source_url") != source["url"] or quote.get("source_title") != source["title"]:
        raise EvidenceError("인용·첨언의 출처가 실제 검색 근거와 일치하지 않습니다.")


def prioritize_case_candidates(candidates, targets=()):
    """Prefer actual cited case-labelled URLs, then target name in citation title/summary.
    Labels are only search hints; no URL is added or excluded by this function.
    """
    names = [str(x).casefold() for x in targets if x]
    def rank(candidate):
        words = " ".join(str(candidate.get(k, "")) for k in ("case_hint", "title", "summary", "url")).casefold()
        matched = any(name in words for name in names)
        return (not matched, not bool(candidate.get("case_hint")))
    return sorted(candidates, key=rank)


def discovery_case_hints(candidates):
    """Bounded names from real annotated URLs; never a qualification or cache record."""
    return list(dict.fromkeys(c["case_hint"] for c in candidates if c.get("case_hint")))[:4]
