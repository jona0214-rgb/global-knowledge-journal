"""Evidence extracted from hosted web-search citations, not model-written URLs."""
from __future__ import annotations

import re
from collections import Counter
from .source_search_policy import case_lead_title
from .text_integrity import HANGUL, source_language_group, foreign_group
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
             "missing_titles": 0, "action_types": {}, "query_script_counts": {}, "query_site_filter_count":0,
             "message_count": 0, "output_text_parts": 0,
             "raw_text_results": 0, "search_sources_present": 0, "search_sources_nonempty": 0,
             "results_present": 0, "results_nonempty": 0, "annotations_nonempty": 0}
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
        stats["message_count"] += 1
        for part in get_value(item, "content", []) or []:
            if get_value(part, "type") != "output_text":
                continue
            stats["output_text_parts"] += 1
            text = get_value(part, "text", "") or ""
            annotations = [a for a in get_value(part, "annotations", []) or []
                           if get_value(a, "type") == "url_citation"]
            stats["annotations_nonempty"] += int(bool(annotations))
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
                # Common Markdown labels remain discovery hints only.
                clean = re.sub(r"[*_`#]", "", summary).strip(" -•")
                match = re.match(r"^(?:CASE(?:\s+\d+)?|사례(?:\s*\d+)?)\s*[:：]\s*([^|\r\n]{3,150})(?:\||$)", clean, re.I)
                if not match and isinstance(start,int) and 0<=start<=len(text):
                    lo = text.rfind("\n",0,start)+1
                    prev = text[text.rfind("\n",0,max(0,lo-1))+1:max(0,lo-1)]
                    prev = re.sub(r"[*_`#]", "", prev).strip(" -•")
                    match = re.match(r"^(?:CASE(?:\s+\d+)?|사례(?:\s*\d+)?)\s*[:：]\s*([^|\r\n]{3,150})(?:\||$)", prev,re.I)
                hint = match.group(1).strip() if match else ""
                if re.search(r"https?://|@|[<>\x00]",hint):
                    hint = ""
                hint = hint or case_lead_title(get_value(annotation, "title", ""))
                add(get_value(annotation, "url", ""), get_value(annotation, "title", ""),
                    "url_citation", summary, hint)
    action_types, query_scripts = Counter(), Counter()
    for item in completed:
        action = get_value(item, "action")
        action_type = get_value(action,"type")
        # Optional SDK extras: API text_result URLs are candidates only.
        results_field=get_value(item,"results")
        stats["results_present"]+=int(results_field is not None)
        if isinstance(results_field,list):
            stats["results_nonempty"]+=int(bool(results_field))
            for row in results_field:
                if get_value(row,"type")=="text_result":
                    stats["raw_text_results"]+=1
                    add(get_value(row,"url",""),get_value(row,"title","") or "","web_search_text_result")
        sources_field=get_value(action,"sources")
        stats["search_sources_present"]+=int(sources_field is not None)
        if isinstance(sources_field,list):stats["search_sources_nonempty"]+=int(bool(sources_field))
        action_types[action_type if action_type in {"search","open_page","find_in_page"} else "unknown"] += 1
        if action_type in {"open_page","find_in_page"}:
            url=get_value(action,"url","")
            if url:
                stats["raw_tool_urls"]+=1
                add(url,"","web_search_sources")
        if action_type != "search":
            for source in sources_field or []:
                if get_value(source,"type")=="url":
                    stats["raw_tool_urls"]+=1
                    add(get_value(source,"url",""),"","web_search_sources")
            continue
        queries=get_value(action,"queries",[]) or []
        if not isinstance(queries,list):
            queries=[]
        for q in dict.fromkeys(str(x) for x in queries+[get_value(action,"query","")] if isinstance(x,str) and x.strip()):
            query_scripts["ko" if HANGUL.search(q) else "non_ko_or_other"]+=1
            stats["query_site_filter_count"]+=int(bool(re.search(r"\bsite:[A-Za-z0-9.-]+",q,re.I)))
        for source in get_value(action, "sources", []) or []:
            if get_value(source, "type") != "url":
                continue
            stats["raw_tool_urls"] += 1
            add(get_value(source, "url", ""), "", "web_search_sources")
    stats["action_types"] = dict(action_types)
    stats["query_script_counts"] = dict(query_scripts)
    stats["unique_candidates"] = len(results)
    stats["missing_titles"] = sum(not d["title"] for d in results.values())
    stats["returned_candidates"] = min(limit, len(results))
    return list(results.values())[:limit], stats


def extract_evidence(response, count: int = 6, *, limit: int | None = None) -> list[dict]:
    candidates, _ = discover_candidates(response, limit=limit or count)
    if len(candidates) < count:
        raise EvidenceError(f"독립된 웹 검색 출처 후보 {len(candidates)}개: 최소 {count}개 필요.")
    return candidates

def validate_source_bindings(report: dict, evidence: list[dict], *, allow_partial=False) -> None:
    """Enforce provenance deterministically even if model schema is bypassed."""
    from .source_observation import enabled
    if not (1<=len(evidence)<=6 if allow_partial or enabled() else len(evidence)==6):
        raise EvidenceError("웹 검색 근거 6개가 모두 필요합니다.")
    sources = report.get("sources", [])
    if len(sources) != len(evidence):
        raise EvidenceError("보고서 출처 수와 검색 근거 수가 다릅니다.")
    known = {canonical_url(item["url"]): item for item in evidence}
    if "" in known or len(known) != len(evidence):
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
    # Strong script inconsistency only; bilingual/mixed sources still require
    # independent semantic review of the selected original passage.
    original = source.get("document_text","")
    if quote.get("source_language") == "ko" and foreign_group(source_language_group(source)) and not HANGUL.search(original):
        raise EvidenceError("외국어 원문 인용은 원어 요약과 한국어 번역을 별도로 제공해야 합니다.")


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
    return list(dict.fromkeys(h for c in candidates if
                 (h:=c.get("case_hint") or case_lead_title(c.get("title","")))))[:4]
