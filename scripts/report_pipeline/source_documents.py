"""Retrieve public source documents independently of model-written search summaries."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import hashlib
import http.client
from html.parser import HTMLParser
import io
import ipaddress
import re
import socket
import ssl
from urllib.parse import urljoin, urlsplit

from .source_evidence import EvidenceError, canonical_url

MAX_BYTES = 8 * 1024 * 1024
MAX_TEXT = 9000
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
    BREAK = {"p", "div", "section", "article", "h1", "h2", "h3", "li", "br", "tr"}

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
            if tag in self.SKIP:
                self.skip.append(tag)
            return
        if tag in self.SKIP:
            self.skip.append(tag)
        elif tag == "title":
            self.in_title = True
        elif tag == "meta":
            key = (a.get("name") or a.get("property") or "").lower()
            if key.startswith(("citation_", "dc.", "og:")) or key in {"description", "abstract", "author"}:
                content = normalized_text(a.get("content") or "")[:4000]
                if content:
                    self.meta.setdefault(key, [])
                    if len(self.meta[key]) < 10:
                        self.meta[key].append(content)
        elif tag in self.BREAK:
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if self.skip:
            if tag == self.skip[-1]:
                self.skip.pop()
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


def extract_document(data: bytes, content_type: str, charset: str = "utf-8") -> tuple[dict, str]:
    if content_type == "application/pdf":
        from pypdf import PdfReader
        reader = PdfReader(io.BytesIO(data))
        metadata = {"pdf_title": [str(reader.metadata.title or "")[:400]],
                    "pdf_author": [str(reader.metadata.author or "")[:400]]} if reader.metadata else {}
        text = "\n".join(page.extract_text() or "" for page in reader.pages[:3])
    elif content_type in {"text/html", "application/xhtml+xml"}:
        parser = DocumentParser()
        try:
            parser.feed(data.decode(charset, errors="replace"))
        except LookupError:
            parser.feed(data.decode("utf-8", errors="replace"))
        metadata = parser.meta
        metadata["page_title"] = [normalized_text(" ".join(parser.title))[:400]]
        # Abstract/description metadata is source-provided, not a search summary.
        abstracts = [v for key in ("citation_abstract", "dc.description", "description", "og:description", "abstract")
                     for v in metadata.get(key, [])]
        text = "\n".join(abstracts) + "\n" + "".join(parser.parts)
    else:
        raise EvidenceError("unsupported source format")
    text = normalized_text(text)[:MAX_TEXT]
    if len(text) < 250:
        raise EvidenceError("insufficient original document text")
    return metadata, text


def retrieve_document(candidate: dict) -> dict:
    url = candidate["url"]
    for _ in range(4):
        host, ip, path = public_https_target(url)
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
                    raise EvidenceError("redirect without target")
                url = urljoin(url, target)
                continue
            if response.status != 200:
                raise EvidenceError(f"source HTTP {response.status}")
            if response.getheader("Content-Encoding", "identity").lower() != "identity":
                raise EvidenceError("unsupported source compression")
            content_type = response.headers.get_content_type()
            if content_type not in {"text/html", "application/xhtml+xml", "application/pdf"}:
                raise EvidenceError("unsupported source format")
            data = response.read(MAX_BYTES + 1)
            if len(data) > MAX_BYTES:
                raise EvidenceError("source exceeds retrieval limit")
            metadata, text = extract_document(data, content_type, response.headers.get_content_charset() or "utf-8")
            return {**candidate, "document_url": url, "retrieved_at": datetime.now(timezone.utc).isoformat(),
                    "document_sha256": hashlib.sha256(text.encode()).hexdigest(),
                    "document_metadata": metadata, "document_text": text}
        finally:
            conn.close()
    raise EvidenceError("too many redirects")


def retrieve_candidates(candidates: list[dict]) -> list[dict]:
    def safely_fetch(candidate):
        try:
            return retrieve_document(candidate)
        except Exception:
            # Unreachable, private, paywalled or unreadable candidates are not evidence.
            return None
    selected = []
    seen_url, seen_hash, seen_doi = set(), set(), set()
    with ThreadPoolExecutor(max_workers=4) as pool:
        for doc in pool.map(safely_fetch, candidates[:12]):
            if doc is None:
                continue
            url = canonical_url(doc["document_url"])
            digest = doc["document_sha256"]
            doi = next(iter(doc["document_metadata"].get("citation_doi", [])), "").lower()
            if url not in seen_url and digest not in seen_hash and (not doi or doi not in seen_doi):
                selected.append(doc)
                seen_url.add(url)
                seen_hash.add(digest)
                if doi:
                    seen_doi.add(doi)
    if len(selected) < 6:
        raise EvidenceError(f"직접 읽을 수 있는 독립 원문 {len(selected)}개: 최소 6개 필요.")
    return selected


def select_verified_documents(documents: list[dict], assessment: dict) -> list[dict]:
    """Require a source-specific, verbatim evidence anchor for each accepted document."""
    allowed = {"primary_research", "official_report", "primary_document", "scholarly_review", "authoritative_reference"}
    primary = {"primary_research", "official_report", "primary_document"}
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
        publisher = str(item.get("publisher", "")).strip()
        scope = str(item.get("scope", "")).strip()
        kind = item.get("kind")
        if (kind not in allowed or not publisher or not scope or len(anchor) < 45
                or anchor not in doc["document_text"]):
            continue
        selected.append({**{k: v for k, v in doc.items() if k != "summary"}, "kind": kind, "publisher": publisher, "scope": scope,
                         "anchor_sha256": hashlib.sha256(anchor.encode()).hexdigest()})
        seen.add(index)
    selected.sort(key=lambda item: item["kind"] not in primary)
    selected = selected[:6]
    if len(selected) != 6 or not any(item["kind"] in primary for item in selected):
        raise EvidenceError("적합한 원문 6개와 최소 1개 1차 자료가 필요합니다.")
    return selected


def public_evidence(documents: list[dict]) -> list[dict]:
    """Do not publish copied document text or full metadata descriptions."""
    fields = {"url", "title", "summary", "document_url", "retrieved_at", "document_sha256",
              "kind", "publisher", "scope", "anchor_sha256", "review_anchors"}
    return [{k: v for k, v in doc.items() if k in fields} for doc in documents]


def validate_review_anchors(report: dict, documents: list[dict], verdict: dict) -> None:
    """Require independently retrieved passages for every section and highlighted paraphrase."""
    by_key = {f"source_{i}": doc for i, doc in enumerate(documents, 1)}
    expected = {s["id"]: set(s.get("source_keys", [])) for s in report.get("sections", [])}
    quote = report.get("quotation", {})
    expected["quotation"] = {k for k, d in by_key.items() if d["url"] == quote.get("source_url")}
    covered = set()
    audit = []
    primary_case = False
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
                or len(anchor) < 45 or anchor not in doc["document_text"]):
            raise EvidenceError("검토의 원문 근거 또는 섹션 출처 연결이 잘못되었습니다.")
        covered.add((field, key))
        audit.append((key, {"field": field, "passage_sha256": hashlib.sha256(anchor.encode()).hexdigest()}))
        if field == "04" and doc["kind"] in {"primary_research", "official_report", "primary_document"}:
            primary_case = True
    required = {(field, key) for field, keys in expected.items() for key in keys}
    if any(not keys for keys in expected.values()) or covered != required or ("04" in expected and not primary_case):
        raise EvidenceError("모든 섹션의 출처별 원문 근거·인용 요약 및 사례의 직접 1차 근거가 필요합니다.")
    for doc in documents:
        doc["review_anchors"] = []
    for key, entry in audit:
        if entry not in by_key[key]["review_anchors"]:
            by_key[key]["review_anchors"].append(entry)
