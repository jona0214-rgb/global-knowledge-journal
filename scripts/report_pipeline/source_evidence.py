"""Evidence extracted from hosted web-search citations, not model-written URLs."""
from __future__ import annotations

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


def extract_evidence(response, count: int = 6, *, limit: int | None = None) -> list[dict]:
    """Accept only completed hosted-search responses and actual citation annotations.

    Evidence paragraphs are research summaries, not verbatim source passages. Associate
    each only with its one annotated URL; discard ambiguous/multi-source paragraphs.
    """
    output = get_value(response, "output", []) or []
    if get_value(response, "status") != "completed" or not any(
        get_value(item, "type") == "web_search_call" and get_value(item, "status") == "completed"
        for item in output
    ):
        raise EvidenceError("완료된 웹 검색 결과가 없습니다.")
    results = {}
    for item in output:
        if get_value(item, "type") != "message":
            continue
        for part in get_value(item, "content", []) or []:
            if get_value(part, "type") != "output_text":
                continue
            text = get_value(part, "text", "")
            annotations = get_value(part, "annotations", []) or []
            pos = 0
            for line in text.splitlines(keepends=True):
                end = pos + len(line)
                citations = {}
                for annotation in annotations:
                    if get_value(annotation, "type") != "url_citation":
                        continue
                    start = get_value(annotation, "start_index")
                    stop = get_value(annotation, "end_index")
                    url = get_value(annotation, "url", "")
                    title = get_value(annotation, "title", "")
                    normalized = canonical_url(url)
                    if (
                        isinstance(start, int) and isinstance(stop, int)
                        and pos <= start < end and start <= stop <= end
                        and normalized and isinstance(title, str) and title.strip()
                        and not any(c in title for c in "<>\r\n")
                    ):
                        citations[normalized] = {"url": url, "title": title.strip()}
                summary = line.strip()
                if len(summary) >= 80 and len(citations) == 1:
                    key, source = next(iter(citations.items()))
                    if key not in results:
                        results[key] = {**source, "summary": summary[:3000]}
                pos = end
    if len(results) < count:
        raise EvidenceError(f"독립된 웹 검색 인용 근거 {len(results)}개: 최소 {count}개 필요.")
    return list(results.values())[:limit or count]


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
