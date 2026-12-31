"""Retrieve public source documents independently of model-written search summaries."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from collections import Counter
from datetime import datetime, timezone
import hashlib
import http.client
from html.parser import HTMLParser
import io
import ipaddress
import json
import re
import socket
import ssl
from urllib.parse import quote, unquote, urljoin, urlsplit

from .source_evidence import EvidenceError, canonical_url
from .case_evidence import qualified_case, has_case, valid_case, empty_case
from . import source_observation as obs
from .document_identity import html_identity, structural_region, labelled_records, origin_records, norm as identity_norm, org_key, valid_record, overlay_region, utility_title
from .source_similarity import text_fingerprint, near_duplicate
from .work_identity import work_keys,candidate_keys,public_aliases,kci_key,same_work
from .cache_url import attempt_key
from .text_integrity import decode_html, usable_text
from .source_search_policy import choose_context_with_language

MAX_BYTES = 8 * 1024 * 1024
MAX_TEXT = 24000
# Primary means firsthand evidence for the particular case, not necessarily a paper.
DIRECT_SOURCE_KINDS = frozenset({"primary_research", "official_report", "primary_document",
                                "firsthand_reporting", "primary_media"})
SOURCE_KINDS = DIRECT_SOURCE_KINDS | frozenset({
    "scholarly_review", "authoritative_reference", "professional_explainer",
    "editorial_report", "reference_work", "documentary_transcript",
})
GAP = " [SOURCE EXTRACT GAP] "
TOPIC_SECTIONS = re.compile(r"\b(?:abstract|methods?|methodology|materials and methods|results?|discussion|limitations?|conclusions?)\b|초록|연구 방법|연구방법|연구 결과|연구결과|한계|결론", re.I)
RETRACTION = re.compile(r"\b(?:retracted article|this article has been retracted|retraction notice|retraction of)\b|논문\s*철회", re.I)


def select_document_text(text: str) -> str:
    """Keep the introduction plus bounded passages near methods/results/limitations headings."""
    text = normalized_text(text)
    if len(text) <= MAX_TEXT:
        return text
    intervals = [(0, 7000)]
    for match in TOPIC_SECTIONS.finditer(text):
        if match.start() < 7000:
            continue
        intervals.append((max(0, match.start()-150), min(len(text), match.start()+1400)))
        if len(intervals) >= 12:
            break
    intervals.append((max(0, len(text)-2000), len(text)))
    merged = []
    for lo, hi in sorted(intervals):
        if merged and lo <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(hi, merged[-1][1]))
        else:
            merged.append((lo, hi))
    return GAP.join(text[lo:hi] for lo, hi in merged)[:MAX_TEXT]
RETAIL_DOMAINS = ("yes24.com", "aladin.co.kr", "kyobobook.co.kr", "amazon.com",
                  "amazon.co.jp", "bookshop.org", "barnesandnoble.com")


def normalized_text(text: str) -> str:
    return " ".join(text.split())


def public_https_target(url: str) -> tuple[str, str, str]:
    """Validate every hop; return a pinned public IP, hostname and request path."""
    if not canonical_url(url):
        raise EvidenceError("invalid document URL")
    p = urlsplit(url)
    if p.scheme != "https" or p.port not in (None, 443):
        raise EvidenceError("only public HTTPS documents are allowed")
    host = p.hostname or ""
    if any(host == d or host.endswith("." + d) for d in RETAIL_DOMAINS):
        raise EvidenceError("retail listing is not documentary evidence")
    addresses = socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)
    ips = [row[4][0] for row in addresses]
    if not ips or any(not ipaddress.ip_address(ip).is_global for ip in ips):
        raise EvidenceError("non-public source address")
    # Pin the resolved IP to prevent a second DNS lookup changing the destination.
    ip = next((ip for ip in ips if ":" not in ip), ips[0])
    return host, ip, (p.path or "/") + ("?" + p.query if p.query else "")


class PinnedHTTPSConnection(http.client.HTTPSConnection):
    def __init__(self, host: str, ip: str):
        super().__init__(host, timeout=12, context=ssl.create_default_context())
        self.ip = ip

    def connect(self):
        raw = socket.create_connection((self.ip, 443), self.timeout)
        try:
            self.sock = self._context.wrap_socket(raw, server_hostname=self.host)
        except BaseException:
            raw.close()
            raise


class DocumentParser(HTMLParser):
    """Keep actual visible content and bibliographic metadata, never scripts."""
    SKIP = {"script", "style", "noscript", "svg", "iframe", "nav", "footer", "header"}
    VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "param", "source", "track", "wbr"}
    BREAK = {"p", "div", "section", "article", "h1", "h2", "h3", "h4", "h5", "h6", "li", "br", "tr", "td", "th", "dt", "dd"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.skip = []
        self.parts = []
        self.meta = {}
        self.in_title = False
        self.title = []

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if self.skip:
            if tag not in self.VOID:
                self.skip.append(tag)
            return
        hidden = ("hidden" in a or str(a.get("aria-hidden", "")).lower() == "true"
                  or bool(re.search(r"display\s*:\s*none|visibility\s*:\s*hidden", str(a.get("style", "")), re.I)))
        if tag in self.SKIP or structural_region(tag,a) or overlay_region(tag,a) or hidden:
            if tag not in self.VOID:
                self.skip.append(tag)
        elif tag == "html":
            language = str(a.get("lang") or a.get("xml:lang") or "").strip()
            if re.fullmatch(r"[A-Za-z]{2,3}(?:[-_][A-Za-z0-9]{2,8}){0,3}",language):
                self.meta["html_language"]=[language.lower()]
        elif tag == "title":
            self.in_title = True
        elif tag == "meta":
            key = (a.get("name") or a.get("property") or "").lower()
            if key.startswith(("citation_", "dc.", "og:", "article:")) or key in {"description", "abstract", "author", "application-name"}:
                content = normalized_text(a.get("content") or "")[:4000]
                if content:
                    self.meta.setdefault(key, [])
                    if len(self.meta[key]) < 10:
                        self.meta[key].append(content)
        elif tag in self.BREAK:
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if self.skip:
            if tag in self.skip:
                # Close the most recent matching skipped element; do not expose nested hidden text.
                index = len(self.skip) - 1 - self.skip[::-1].index(tag)
                del self.skip[index:]
        elif tag == "title":
            self.in_title = False
        elif tag in self.BREAK:
            self.parts.append("\n")

    def handle_data(self, data):
        if not self.skip:
            if self.in_title:
                self.title.append(data)
            else:
                self.parts.append(data)


def extract_document(data: bytes, content_type: str, charset: str | None = None, document_url: str = "") -> tuple[dict, str]:
    if content_type == "application/pdf":
        from pypdf import PdfReader
        reader = PdfReader(io.BytesIO(data))
        metadata = {"pdf_title": [str(reader.metadata.title or "")[:400]],
                    "pdf_author": [str(reader.metadata.author or "")[:400]]} if reader.metadata else {}
        pages = [page.extract_text() or "" for page in reader.pages[:24]]
        text = "\n".join(pages)
        metadata["identity_records"] = labelled_records(pages[0], pdf=True)[:10] if pages else []
        metadata["identity_records"] += origin_records(text)[:6]
    elif content_type in {"text/html", "application/xhtml+xml"}:
        parser = DocumentParser()
        try:
            raw_text, encoding = decode_html(data, charset)
        except ValueError as exc:
            raise EvidenceError("document encoding not verifiable") from exc
        parser.feed(raw_text)
        metadata = parser.meta
        metadata["original_encoding"] = [encoding]
        proof = {}
        records, heading = html_identity(raw_text, document_url, proof)
        if proof:
            metadata["official_identity_evidence"] = proof
        body_raw = "".join(parser.parts)
        metadata["identity_records"] = records[:10] + origin_records(body_raw)[:6]
        if heading and identity_norm(heading) in identity_norm(body_raw):
            metadata["identity_heading"] = [heading]
        metadata["page_title"] = [normalized_text(" ".join(parser.title))[:400]]
        # Abstract/description metadata is source-provided, not a search summary.
        abstracts = [v for key in ("citation_abstract", "dc.description", "description", "og:description", "abstract")
                     for v in metadata.get(key, [])]
        text = "\n".join(abstracts) + "\n" + "".join(parser.parts)
    else:
        raise EvidenceError("unsupported source format")
    if RETRACTION.search(normalized_text(text)[:3500]) or any(
            RETRACTION.search(v) for key, values in metadata.items()
            if key in {"page_title", "citation_title", "pdf_title", "og:title"} for v in values):
        raise EvidenceError("retracted document or retraction notice")
    text = select_document_text(text)
    # The heading is a verified fallback only if it survives the actual body extract.
    if metadata.get("identity_heading") and identity_norm(metadata["identity_heading"][0]) not in identity_norm(text):
        metadata.pop("identity_heading",None)
    if "�" in text:
        raise EvidenceError("document text encoding not verifiable")
    if len(text) < 250:
        raise EvidenceError("insufficient original document text")
    return metadata, text


def crossref_record_status(record: dict, doi: str) -> dict:
    """Check the original DOI's updated-by field (Crossref / Retraction Watch)."""
    message = record.get("message", {})
    if record.get("status") != "ok" or message.get("DOI", "").lower() != doi.lower():
        raise EvidenceError("Crossref DOI identity unverified")
    updates = message.get("updated-by", [])
    types = [str(update.get("type", "")).lower() for update in updates]
    if any(any(term in kind for term in ("retract", "withdraw", "concern", "correction", "erratum")) for kind in types):
        raise EvidenceError("source has retraction, correction or concern notice")
    if any(RETRACTION.search(t) or t.lower().startswith("retracted:") for t in message.get("title", [])):
        raise EvidenceError("Crossref retracted title")
    return {"status": "crossref_no_linked_adverse_update", "doi": doi,
            "checked_at": datetime.now(timezone.utc).isoformat(),
            "metadata_url": "https://api.crossref.org/works/" + quote(doi, safe="/"),
            "title": message.get("title", [])[:1], "journal": message.get("container-title", [])[:1],
            "publisher": str(message.get("publisher", ""))[:400],
            "language": str(message.get("language", ""))[:20],
            "update_types": types}


def check_doi_status(metadata: dict, url: str) -> dict:
    doi = next(iter(metadata.get("citation_doi", [])), "").strip()
    if not doi and (urlsplit(url).hostname or "") in {"doi.org", "dx.doi.org"}:
        doi = unquote(urlsplit(url).path.lstrip("/"))
    doi = re.sub(r"^(?:https?://(?:dx\.)?doi\.org/|doi:\s*)", "", doi, flags=re.I).strip()
    if not doi:
        return {"status": "no_doi_found"}
    if not re.fullmatch(r"10\.\d{4,9}/\S{1,200}", doi, re.I):
        raise EvidenceError("invalid DOI metadata")
    host, ip, path = public_https_target("https://api.crossref.org/works/" + quote(doi, safe="/"))
    conn = PinnedHTTPSConnection(host, ip)
    try:
        conn.request("GET", path, headers={"User-Agent": "GlobalKnowledgeJournal/1.0",
            "Accept": "application/json", "Accept-Encoding": "identity"})
        response = conn.getresponse()
        if response.status != 200:
            raise EvidenceError("Crossref status not verified")
        raw = response.read(2 * 1024 * 1024 + 1)
        if len(raw) > 2 * 1024 * 1024:
            raise EvidenceError("Crossref metadata too large")
        return crossref_record_status(json.loads(raw), doi)
    finally:
        conn.close()


def resolve_document_title(candidate: dict, metadata: dict, doi_check: dict) -> str:
    """Prefer original bibliographic title; use a proven content heading as fallback."""
    bibliographic=(metadata.get("citation_title",[])+doi_check.get("title",[])+metadata.get("dc.title",[]))
    ordinary=(metadata.get("og:title",[])+metadata.get("pdf_title",[])+metadata.get("page_title",[]))
    heading=next(iter(metadata.get("identity_heading",[])),"")
    site_names={org_key(r["name"]) for r in metadata.get("identity_records",[]) if valid_record(r) and
                r["role"] in {"site_label","operator","rights_holder"}}
    site_names.update(org_key(t) for key in ("og:site_name","application-name")
                      for t in metadata.get(key,[]) if usable_text(t))
    def good(t):
        return usable_text(t) and len(t.strip())>=3 and not any(c in t for c in "<>\r\n") and t.strip().casefold() not in {"home","login","sign in","access denied","untitled","error","홈","로그인"} and not utility_title(t,candidate.get("url", ""))
    for t in bibliographic:
        if good(t):return t.strip()
    for t in ordinary:
        if good(t):
            # A masthead-only HTML title is not an article title when the
            # actual document supplies one unambiguous body heading.
            if org_key(t) in site_names:
                if good(heading) and org_key(heading) not in site_names:
                    return heading.strip()
                continue
            return t.strip()
    if good(heading) and org_key(heading) not in site_names:return heading.strip()
    t=candidate.get("title","")
    if good(t) and org_key(t) not in site_names:return t.strip()
    raise EvidenceError("document title not verifiable")


def _retrieval_error(message,stage):
    error=EvidenceError(message);error.stage=stage;return error


def retrieve_document(candidate: dict) -> dict:
    url = candidate["url"]
    for hop in range(4):
        try:host, ip, path = public_https_target(url)
        except EvidenceError as exc:
            exc.stage="redirect_target_policy" if hop else "initial_url_policy"
            raise

        conn = PinnedHTTPSConnection(host, ip)
        try:
            conn.request("GET", path, headers={
                "User-Agent": "GlobalKnowledgeJournal/1.0 (public source verification)",
                "Accept": "text/html,application/xhtml+xml,application/pdf",
                "Accept-Encoding": "identity",
            })
            response = conn.getresponse()
            if response.status in {301, 302, 303, 307, 308}:
                target = response.getheader("Location")
                if not target:
                    raise _retrieval_error("redirect without target","redirect_response")
                url = urljoin(url, target)
                continue
            if response.status != 200:
                raise _retrieval_error(f"source HTTP {response.status}","http_response")
            if response.getheader("Content-Encoding", "identity").lower() != "identity":
                raise _retrieval_error("unsupported source compression","response_encoding")
            content_type = response.headers.get_content_type()
            if content_type not in {"text/html", "application/xhtml+xml", "application/pdf"}:
                raise _retrieval_error("unsupported source format","content_type")
            data = response.read(MAX_BYTES + 1)
            if len(data) > MAX_BYTES:
                raise _retrieval_error("source exceeds retrieval limit","download_limit")
            try:metadata,text=extract_document(data,content_type,response.headers.get_content_charset(),url)
            except EvidenceError as exc:exc.stage="original_extraction";raise
            try:doi_check=check_doi_status(metadata,candidate["url"])
            except EvidenceError as exc:exc.stage="doi_verification";raise
            expected_doi = candidate.get("expected_doi")
            if expected_doi and doi_check.get("doi", "").lower() != expected_doi.lower():
                raise _retrieval_error("bibliographic DOI does not match retrieved original","doi_identity")
            initial_id,final_id=kci_key(candidate["url"]),kci_key(url)
            if initial_id and final_id and initial_id!=final_id:raise _retrieval_error("provider document identity mismatch","provider_identity")
            try:title=resolve_document_title(candidate,metadata,doi_check)
            except EvidenceError as exc:exc.stage="original_title";raise
            discovery_title = candidate.get("title", "")
            return {**candidate, "title": title, "discovery_title": discovery_title if discovery_title != title else "",
                    "doi_check": doi_check, "document_url": url, "retrieved_at": datetime.now(timezone.utc).isoformat(),
                    "document_sha256": hashlib.sha256(text.encode()).hexdigest(),
                    "document_metadata": metadata, "document_text": text}
        finally:
            conn.close()
    raise _retrieval_error("too many redirects","redirect_limit")


def unique_documents(documents: list[dict]) -> list[dict]:
    selected = []
    seen_url, seen_hash, seen_doi = set(), set(), set()
    fingerprints=[];duplicate_reasons=Counter()
    for doc in documents:
        url = canonical_url(doc["document_url"])
        digest = doc["document_sha256"]
        doi = (doc.get("doi_check", {}).get("doi") or next(iter(doc["document_metadata"].get("citation_doi", [])), "")).lower()
        existing=next((i for i,prior in enumerate(selected) if same_work(doc,prior)),None)
        if existing is not None:
            # Keep one independently read original. Never merge body, claims,
            # publisher or case verdict. Preserve safe alternative URLs only.
            original=selected[existing]
            selected[existing]={**original,"alternate_urls":public_aliases(original,[doc.get("url"),doc.get("document_url"),*doc.get("alternate_urls",[])])}
            duplicate_reasons["work_identity"]+=1
            continue
        if not url or url in seen_url or digest in seen_hash or (doi and doi in seen_doi):
            duplicate_reasons["url_digest_or_doi"]+=1
            continue
        body_fp=text_fingerprint(doc.get("document_text",""))
        if any(near_duplicate(body_fp, existing) for existing in fingerprints):
            duplicate_reasons["near_duplicate_body"]+=1
            continue
        selected.append(doc)
        fingerprints.append(body_fp)
        seen_url.add(url)
        seen_hash.add(digest)
        if doi:seen_doi.add(doi)
    if duplicate_reasons:print("Source duplicate screening: "+json.dumps(dict(duplicate_reasons)))
    return selected


def retrieve_candidates(candidates: list[dict], *, require_minimum: bool = True,
                        outcomes: list[dict] | None = None) -> list[dict]:
    # Groups of exact public provider selectors / DOI candidate aliases share
    # one retrieval queue. If the first URL fails, the next is still tried.
    # A successful read NEVER licenses any unopened alias as a second source.
    limited=candidates[:12];groups=[];by_key={}
    for c in limited:
        keys=candidate_keys(c)
        existing=next((by_key[k] for k in keys if k in by_key),None)
        if existing is None:existing=len(groups);groups.append([])
        groups[existing].append(c)
        for k in keys:by_key[k]=existing
    def safely_fetch_group(group):
        results=[];chosen=None
        for c in group:
            if chosen is not None:
                chosen["alternate_urls"]=public_aliases(chosen,[c["url"]])
                results.append((c,None,"duplicate_work_alias","duplicate_alias","already_read_work"));continue
            try:
                doc=retrieve_document(c)
                chosen=doc
                results.append((c,doc,None,"read","original_read"))
            except EvidenceError as exc:
                results.append((c,None,str(exc),"unavailable",getattr(exc,"stage","original_retrieval")))
            except Exception as exc:
                results.append((c,None,type(exc).__name__,"unavailable","original_retrieval"))
        return results
    failures = Counter();fetched=[];skipped=0;detail=[];attempted_count=0
    with ThreadPoolExecutor(max_workers=4) as pool:
        for rows in pool.map(safely_fetch_group,groups):
            for candidate,doc,failure,status,stage in rows:
                if outcomes is not None:
                    outcomes.append({"url": candidate["url"], "status":status,"reason":failure or ""})
                detail.append({"host":urlsplit(candidate["url"]).hostname,"url_id":hashlib.sha256(attempt_key(candidate["url"]).encode()).hexdigest()[:16],"status":status,"stage":stage,"reason":failure or ""})
                if status=="duplicate_alias":skipped+=1;continue
                attempted_count+=1
                if failure:failures[failure]+=1
                elif doc:fetched.append(doc)
    selected=unique_documents(fetched)
    obs.diagnostic("retrieval",dict(failures))
    print("Source retrieval per original: "+json.dumps(detail,ensure_ascii=False))
    print("Source retrieval funnel: " + json.dumps({
        "attempted":attempted_count,"allocated_candidates":len(limited),"aliases_skipped":skipped,
        "retrieved":len(fetched),"unique_documents":len(selected),"duplicates":len(fetched)-len(selected),"rejected":dict(failures),
    },ensure_ascii=False))
    if require_minimum and len(selected)<6:
        raise EvidenceError(f"직접 읽을 수 있는 독립 원문 {len(selected)}개: 최소 6개 필요.")
    return selected


def finalize_observed_documents(documents):
    selected=unique_documents(documents)
    if not selected:raise EvidenceError("no qualified original")
    case=qualified_case(selected)
    chosen=choose_context_with_language(selected,case,count=min(6,len(selected)))
    return [doc if doc in case else {**doc,"case_evidence":empty_case()} for doc in selected if doc in chosen]


def finalize_verified_documents(documents: list[dict]) -> list[dict]:
    selected = unique_documents(documents)
    case = qualified_case(selected)
    if len(selected) < 6 or not case:
        raise EvidenceError("적합한 원문 6개와 검증된 실제 사례 근거가 필요합니다.")
    # Lock exactly one case, reserving both corroborating originals when necessary.
    chosen = choose_context_with_language(selected, case)
    # Keep the original selection ordering for stable source keys.
    return [doc if doc in case else {**doc, "case_evidence": empty_case()} for doc in selected if doc in chosen]


def select_verified_documents(documents: list[dict], assessment: dict, *, require_complete: bool = True) -> list[dict]:
    """Require a source-specific, verbatim evidence anchor for each accepted document."""
    if not isinstance(assessment, dict) or not isinstance(assessment.get("sources"), list):
        raise EvidenceError("원문 출처 평가 응답이 잘못되었습니다.")
    selected = []
    seen = set()
    for item in assessment["sources"]:
        if not isinstance(item, dict):
            continue
        index = item.get("index")
        if type(index) is not int or not 0 <= index < len(documents) or index in seen:
            continue
        doc = documents[index]
        anchor = normalized_text(str(item.get("anchor", "")))
        case = item.get("case_evidence", empty_case())
        publisher = str(item.get("publisher", "")).strip()
        scope = str(item.get("scope", "")).strip()
        kind = item.get("kind")
        metadata = doc.get("document_metadata", {})
        crossref = doc.get("doi_check", {})
        journal = next(iter(metadata.get("citation_journal_title", []) or crossref.get("journal", [])), "").strip()
        if journal:
            # Publisher identity is locked to publisher-provided metadata when available.
            publisher = journal
        actual_title = next(iter(metadata.get("citation_title", []) or crossref.get("title", [])), "")
        if actual_title:
            actual_words = set(re.findall(r"\w+", actual_title.casefold()))
            cited_words = set(re.findall(r"\w+", doc["title"].casefold()))
            if actual_words and cited_words and len(actual_words & cited_words) / min(len(actual_words), len(cited_words)) < 0.5:
                continue
        if (kind not in SOURCE_KINDS or not publisher or not scope or len(anchor) < 45
                or len(anchor) > 240 or GAP.strip() in anchor or anchor not in doc["document_text"]
                or not valid_case(case, kind)):
            continue
        anchor_start = doc["document_text"].find(anchor)
        selected.append({**{k: v for k, v in doc.items() if k not in {"summary", "case_hint"}}, "kind": kind, "publisher": publisher, "scope": scope,
                         "case_evidence": case, "anchor_sha256": hashlib.sha256(anchor.encode()).hexdigest(),
                         "qualification_anchor_start": anchor_start, "qualification_anchor_end": anchor_start + len(anchor)})
        seen.add(index)
    return finalize_verified_documents(selected) if require_complete else selected


def public_evidence(documents: list[dict]) -> list[dict]:
    """Do not publish copied document text or full metadata descriptions."""
    fields = {"url", "title", "discovery", "document_url", "retrieved_at", "document_sha256",
              "kind", "publisher", "scope", "anchor_sha256", "review_anchors", "doi_check", "case_evidence", "publisher_identity", "source_origins", "case_review_proof"}
    result = []
    for doc in documents:
        entry = {k: v for k, v in doc.items() if k in fields}
        entry["work_identity_keys"] = list(work_keys(doc))
        entry["bibliographic_metadata"] = {
            k: v for k, v in doc.get("document_metadata", {}).items()
            if k in {"citation_title", "citation_author", "citation_journal_title", "citation_doi",
                     "citation_publication_date", "citation_date", "dc.title", "citation_publisher", "dc.date", "dc.publisher", "dc.creator",
                     "author", "article:author", "article:published_time", "og:site_name", "pdf_title", "pdf_author", "official_identity_evidence"}
        }
        result.append(entry)
    return result


def validate_review_anchors(report: dict, documents: list[dict], verdict: dict) -> None:
    """Require independently retrieved passages for every section and highlighted paraphrase."""
    by_key = {f"source_{i}": doc for i, doc in enumerate(documents, 1)}
    from .source_observation import case_omitted
    expected = {s["id"]: set(s.get("source_keys", [])) for s in report.get("sections", []) if not case_omitted(report,s)}
    quote = report.get("quotation", {})
    expected["quotation"] = {k for k, d in by_key.items() if d["url"] == quote.get("source_url")}
    covered = set()
    audit = []
    case_documents = []
    anchors = verdict.get("anchors")
    if not isinstance(anchors, list):
        raise EvidenceError("원문 근거 검토 결과가 누락되었습니다.")
    for check in anchors:
        if not isinstance(check, dict) or not isinstance(check.get("passage"), str):
            raise EvidenceError("원문 근거 검토 형식이 잘못되었습니다.")
        field, key = check.get("field"), check.get("source_key")
        doc = by_key.get(key)
        anchor = normalized_text(check.get("passage", ""))
        if (not doc or field not in expected or key not in expected[field]
                or len(anchor) < 45 or GAP.strip() in anchor or anchor not in doc["document_text"]):
            raise EvidenceError("검토의 원문 근거 또는 섹션 출처 연결이 잘못되었습니다.")
        covered.add((field, key))
        entry = {"field": field, "passage_sha256": hashlib.sha256(anchor.encode()).hexdigest()}
        # ID and offsets are generated and resolved in passage_index, never model-written offsets.
        if "passage_id" in check:
            entry.update({k: check[k] for k in ("passage_id", "start", "end")})
        audit.append((key, entry))
        if field == "04" and doc not in case_documents:
            case_documents.append(doc)
    required = {(field, key) for field, keys in expected.items() for key in keys}
    if any(not keys for keys in expected.values()) or covered != required or ("04" in expected and not has_case(case_documents) and not obs.enabled()):
        raise EvidenceError("모든 섹션의 출처별 원문 근거·인용 요약 및 검증된 실제 사례 근거가 필요합니다.")
    for doc in documents:
        doc["review_anchors"] = []
    for key, entry in audit:
        if entry not in by_key[key]["review_anchors"]:
            by_key[key]["review_anchors"].append(entry)
