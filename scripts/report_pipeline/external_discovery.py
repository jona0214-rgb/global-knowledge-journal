"""Low-cost, bounded bibliographic candidate discovery; metadata is not evidence."""
from __future__ import annotations

import json
import re
from urllib.parse import quote, urlencode, urlsplit, urlunsplit

from .source_documents import PinnedHTTPSConnection, public_https_target
from .source_evidence import EvidenceError, canonical_url, get_value
from .official_sources import facet_queries
from .cache_url import public_url
from .text_integrity import HANGUL

MAX_JSON_BYTES = 2 * 1024 * 1024
DOI_PATTERN = re.compile(r"10\.\d{4,9}/\S{1,200}", re.I)
BIOMED_CATEGORIES = {"생명·건강", "자연·환경·지리"}
ARCHIVE_CATEGORIES={"인문·철학","역사·문화","예술·디자인","언어·미디어·지식"}
# Query terms are actual hosted search tool metadata, never invented model prose.
def search_query_terms(response, topic: str) -> list[str]:
    queries = []
    for item in get_value(response, "output", []) or []:
        if get_value(item, "type") != "web_search_call" or get_value(item, "status") != "completed":
            continue
        action = get_value(item, "action")
        if get_value(action, "type") != "search":
            continue
        vals = get_value(action, "queries", []) or []
        if not isinstance(vals, list):
            vals = []
        vals = vals + [get_value(action, "query", "")]
        for q in vals:
            if not isinstance(q, str):
                continue
            q = re.sub(r"\b(?:site|filetype|inurl|intitle):\S+", "", q, flags=re.I)
            q = " ".join(q.split())[:200]
            if q and q not in queries:
                queries.append(q)
    short_topic = " ".join(topic.split())[:200]
    if short_topic and not queries:
        queries.append(short_topic)
    return queries[:4]


def fetch_json(url: str) -> dict:
    """Use existing public-IP pinned TLS policy, fixed provider endpoints, no auth."""
    host, ip, path = public_https_target(url)
    conn = PinnedHTTPSConnection(host, ip)
    try:
        conn.request("GET", path, headers={"User-Agent": "GlobalKnowledgeJournal/1.0 (public bibliographic discovery)",
                                           "Accept": "application/json", "Accept-Encoding": "identity"})
        response = conn.getresponse()
        if response.status != 200:
            raise EvidenceError(f"metadata HTTP {response.status}")
        if response.getheader("Content-Encoding", "identity").lower() != "identity":
            raise EvidenceError("metadata encoding unsupported")
        raw = response.read(MAX_JSON_BYTES+1)
        if len(raw) > MAX_JSON_BYTES:
            raise EvidenceError("metadata response too large")
        decoded = json.loads(raw)
        if not isinstance(decoded, dict):
            raise EvidenceError("invalid metadata response")
        return decoded
    finally:
        conn.close()


def normalized_doi(value) -> str:
    if not isinstance(value, str):
        return ""
    value = value.strip()
    return value.lower() if DOI_PATTERN.fullmatch(value) else ""


def clean_title(value) -> str:
    if not isinstance(value, str) or any(c in value for c in "<>\r\n"):
        return ""
    return value.strip()[:500]


def crossref_candidates(query: str, *, limit: int = 10) -> list[dict]:
    # Provider returns only bibliographic metadata, not abstracts or article text.
    url = "https://api.crossref.org/works?" + urlencode({
        "query.bibliographic": query, "rows": max(1, min(12, limit)),
        "select": "DOI,title,type,resource,link",
    })
    payload = fetch_json(url)
    if payload.get("status") != "ok":
        raise EvidenceError("Crossref response unverified")
    rows = payload.get("message", {}).get("items", [])
    candidates = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        doi = normalized_doi(row.get("DOI"))
        titles = row.get("title") or []
        title = clean_title(titles[0]) if isinstance(titles, list) and titles else ""
        if not doi or not title:
            continue
        resolver="https://doi.org/"+quote(doi,safe="/")
        resource=row.get("resource",{})
        primary=resource.get("primary",{}) if isinstance(resource,dict) else {}
        direct=public_url(primary.get("URL","")) if isinstance(primary,dict) else ""
        links=row.get("link",[])
        # Crossref links are only candidate original locations. No token/auth
        # query URLs, no HTTP fallback, no license/access bypass. DOI check on
        # fresh retrieved original still must match expected_doi.
        alternate=[]
        if isinstance(links,list):
            for link in links[:8]:
                if isinstance(link,dict) and str(link.get("content-type","")).lower() in {"application/pdf","text/html","application/xhtml+xml"}:
                    safe=public_url(link.get("URL",""))
                    if safe:alternate.append(safe)
        urls=list(dict.fromkeys([u for u in [direct,*alternate,resolver] if u]))
        # At most two alternative direct locations plus the resolver; all URLs
        # are individual retrieval slots, not hidden unlimited site retries.
        urls=[u for u in urls if u!=resolver][:2]+[resolver]
        for u in urls:candidates.append({"url":u,"title":title,"expected_doi":doi,"discovery":"crossref_metadata" if u==resolver else "crossref_original_location"})
    return candidates


def europepmc_candidates(query: str, *, limit: int = 10) -> list[dict]:
    # OA designation is a discovery hint only. Fetch the original article separately.
    url = "https://www.ebi.ac.uk/europepmc/webservices/rest/search?" + urlencode({
        "query": f"({query}) AND OPEN_ACCESS:y", "format": "json",
        "resultType": "lite", "pageSize": max(1, min(12, limit)),
    })
    payload = fetch_json(url)
    candidates = []
    for row in payload.get("resultList", {}).get("result", []):
        if not isinstance(row, dict):
            continue
        pmcid = row.get("pmcid", "")
        title = clean_title(row.get("title"))
        if not isinstance(pmcid, str) or not re.fullmatch(r"PMC\d+", pmcid) or not title:
            continue
        candidate = {"url": f"https://pmc.ncbi.nlm.nih.gov/articles/{pmcid}/", "title": title,
                     "discovery": "europepmc_metadata"}
        doi = normalized_doi(row.get("doi"))
        if doi:
            candidate["expected_doi"] = doi
        candidates.append(candidate)
    return candidates


def loc_candidates(query: str, *, limit: int=8) -> list[dict]:
    """Library of Congress public JSON collections search; metadata only."""
    payload=fetch_json("https://www.loc.gov/search/?"+urlencode({"q":query,"fo":"json","c":max(1,min(12,limit))}))
    rows=payload.get("results",[])
    if not isinstance(rows,list):return []
    out=[];seen=set()
    for row in rows[:12]:
        if not isinstance(row,dict):continue
        title=clean_title(row.get("title"));raw=row.get("url") or row.get("id")
        if not title or not isinstance(raw,str):continue
        # LOC documentation notes legacy http item identifiers mirror actual
        # https LOC item URLs. Upgrade ONLY this fixed first-party namespace.
        try:
            p=urlsplit(raw)
            if p.hostname!="www.loc.gov" or p.username or p.password or p.query or p.fragment or p.port not in (None,443 if p.scheme=="https" else 80):continue
        except ValueError:continue
        if p.scheme not in {"https","http"} or not p.path.startswith(("/item/","/collections/","/resource/")):continue
        u=public_url(urlunsplit(("https","www.loc.gov",p.path,"","")))
        if u and u not in seen:
            out.append({"url":u,"title":title,"discovery":"loc_public_collection_metadata"});seen.add(u)
    return out


def discover_external_candidates(response, topic: str, category: str = "", *,
                                 case_targets=(), case_missing=False) -> list[dict]:
    """At most one call/provider. Prefer accessible OA repositories for life/environment."""
    terms = list(dict.fromkeys(facet_queries(topic,category)+search_query_terms(response, topic)))[:4]
    if case_missing:
        # Candidate names are hints only, obtained from actual source metadata.
        # Prefer a known name to the broad report title; use original search
        # terms when no such name exists. No raw source URLs are replayed.
        leads=[" ".join(t.split())[:150] for t in case_targets
               if isinstance(t,str) and t.strip() and not re.search(r"https?://|@|[<>\x00]",t)]
        terms=list(dict.fromkeys(leads[:2]+terms))[:4]
    if not terms:
        return []
    # A real search query is generally more useful than a long Korean article title.
    # Try a different query on the second provider if available.
    providers = [("crossref", crossref_candidates)]
    if category in BIOMED_CATEGORIES:
        providers.insert(0, ("europepmc", europepmc_candidates))
    elif category in ARCHIVE_CATEGORIES:
        providers.insert(0,("loc_collections",loc_candidates))
    lists = []
    for index, (name, provider) in enumerate(providers):
        query = terms[min(index, len(terms)-1)]
        if name=="loc_collections":query=next((t for t in terms if not HANGUL.search(t)),query)
        try:
            candidates = provider(query)
            lists.append(candidates)
            print("External source discovery: " + json.dumps({
                "provider": name, "candidates": len(candidates), "status": "completed",
                "case_missing": bool(case_missing),
            }, ensure_ascii=False))
        except (EvidenceError, OSError, ValueError, TypeError, AttributeError) as exc:
            # The provider is optional; never replace the original retrieval gate.
            print("External source discovery: " + json.dumps({
                "provider": name, "candidates": 0, "status": "unavailable",
                "reason": str(exc) if isinstance(exc, EvidenceError) else type(exc).__name__,
            }, ensure_ascii=False))
    result, seen = [], set()
    # Interleave providers rather than filling the budget from a single database.
    for index in range(max((len(rows) for rows in lists), default=0)):
        for rows in lists:
            if index >= len(rows):
                continue
            candidate = rows[index]
            key = canonical_url(candidate["url"])
            if key and key not in seen:
                result.append(candidate)
                seen.add(key)
    return result[:20]
