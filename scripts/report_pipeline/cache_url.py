"""Conservative public-document cache URL policy; never alters live source retrieval.

Drop only known tracking parameters. Functional selectors must be specific to a
known public document route and pass a narrow value grammar. Unknown, signed or
credential-bearing query URLs are not persisted or sent back to search as URLs.
"""
from __future__ import annotations

import hashlib
import ipaddress
import re
from urllib.parse import parse_qsl, unquote, urlsplit, urlunsplit

from .source_evidence import canonical_url

TRACKING = frozenset({"gclid", "dclid", "fbclid", "msclkid", "yclid", "igshid",
                      "mc_cid", "mc_eid", "_ga", "_gl"})
# Explicit public-document routes observed in Journal's historical catalog, plus
# the public EPA NEPIS document selector. Never allow a key merely by its name.
PUBLIC_SELECTORS = {
    ("www.hup.harvard.edu", "/catalog.php"): {"isbn": r"(?:[0-9]{13}|[0-9]{9}[0-9Xx])"},
    ("hup.harvard.edu", "/catalog.php"): {"isbn": r"(?:[0-9]{13}|[0-9]{9}[0-9Xx])"},
    ("kif.re.kr", "/research/view.do"): {"seq": r"[0-9]{1,12}"},
    ("www.kif.re.kr", "/research/view.do"): {"seq": r"[0-9]{1,12}"},
    ("bok.or.kr", "/contents/contents.do"): {"menuNo": r"[0-9]{1,12}"},
    ("www.bok.or.kr", "/contents/contents.do"): {"menuNo": r"[0-9]{1,12}"},
    ("nepis.epa.gov", "/Exe/ZyPDF.cgi"): {"Dockey": r"[A-Za-z0-9]{6,24}(?:\.PDF|\.pdf)?"},
    # Public articles observed on the National Institute of Ecology site.
    ("www.nie.re.kr", "/nie/main/contents.do"): {"menuNo": r"[0-9]{1,12}"},
    # Exact independently opened public routes, not inferred previous hash-only URLs.
    ("www.nie.re.kr", "/nie/bbs/BMSR00029/view.do"): {"boardId": r"[0-9]{1,12}", "menuNo": r"[0-9]{1,12}"},
    ("www.kci.go.kr", "/kciportal/landing/article.kci"): {"arti_id": r"ART[0-9]{9}"},
    ("kci.go.kr", "/kciportal/landing/article.kci"): {"arti_id": r"ART[0-9]{9}"},
    ("www.kci.go.kr", "/kciportal/ci/sereArticleSearch/ciSereArtiView.kci"): {"sereArticleSearchBean.artiId": r"ART[0-9]{9}"},
    ("www.thebk.co.kr", "/news/articleView.html"): {"idxno": r"[0-9]{1,12}"},
    # Public original read from the actual Suncheon City press-release route.
    ("www.suncheon.go.kr", "/kr/news/0006/0001"): {"mode": r"view", "seq": r"[0-9]{1,12}"},
    ("suncheon.go.kr", "/kr/news/0006/0001"): {"mode": r"view", "seq": r"[0-9]{1,12}"},
}
# Single-key detail routes also require their one exact key, not a listing URL.
REQUIRED_DETAIL_ROUTES=frozenset({
    ("www.kci.go.kr","/kciportal/landing/article.kci"),("kci.go.kr","/kciportal/landing/article.kci"),
    ("www.kci.go.kr","/kciportal/ci/sereArticleSearch/ciSereArtiView.kci"),("www.thebk.co.kr","/news/articleView.html"),
    ("www.nie.re.kr","/nie/bbs/BMSR00029/view.do"),
})
SENSITIVE = re.compile(r"(?:^|[-_])(?:token|session|secret|signature|auth|password|credential|key|code|nonce|jwt|ticket|expires|access|api)(?:$|[-_])", re.I)
HOST = re.compile(r"(?=.{1,253}$)(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$")
BAD_ENCODING = re.compile(r"%(?![A-Fa-f0-9]{2})")
HASH = re.compile(r"^[0-9a-f]{64}$")
URL_REASONS = frozenset({"clean", "tracking_removed", "public_selector", "selector_and_tracking",
    "invalid_url", "non_https", "unsafe_host_or_port", "unsafe_path", "malformed_query",
    "sensitive_query", "unapproved_query", "duplicate_selector", "invalid_selector"})


def normalize_cache_url(value):
    """Return (safe URL or empty, controlled policy reason). Idempotent."""
    if not isinstance(value, str) or len(value) > 1500 or not value:
        return "", "invalid_url"
    url = canonical_url(value)
    if not url:
        return "", "invalid_url"
    parts = urlsplit(url)
    if parts.scheme != "https":
        return "", "non_https"
    host = parts.hostname or ""
    try:
        if parts.port not in (None, 443):
            return "", "unsafe_host_or_port"
        try:
            if not ipaddress.ip_address(host).is_global:
                return "", "unsafe_host_or_port"
        except ValueError:
            if (not HOST.fullmatch(host) or host.endswith((".local", ".localhost", ".internal", ".test", ".invalid"))
                    or host == "localhost"):
                return "", "unsafe_host_or_port"
    except ValueError:
        return "", "unsafe_host_or_port"
    try:
        path = unquote(parts.path, errors="strict")
    except UnicodeError:
        return "", "unsafe_path"
    if (BAD_ENCODING.search(parts.path) or any(ord(ch)<32 or ord(ch)==127 or ch=="\\" for ch in path)
            or re.search(r";\s*(?:jsessionid|phpsessid|sessionid)\s*=",path,re.I)
            or re.search(r"%3b(?:jsessionid|phpsessid|sessionid)%3d",path,re.I)
            or any(segment.casefold() in {"session", "oauth", "oauth2", "access_token", "signed"}
                   for segment in path.split("/"))):
        return "", "unsafe_path"
    if not parts.query:
        if len(PUBLIC_SELECTORS.get((host,parts.path),{}))>1 or (host,parts.path) in REQUIRED_DETAIL_ROUTES:
            return "", "invalid_selector"
        return url, "clean"
    if ";" in parts.query or BAD_ENCODING.search(parts.query):
        return "", "malformed_query"
    try:
        pairs = parse_qsl(parts.query, keep_blank_values=True, strict_parsing=True,
                          encoding="utf-8", errors="strict", max_num_fields=32)
    except (ValueError, UnicodeError):
        return "", "malformed_query"
    raw_parts = parts.query.split("&")
    if len(pairs) != len(raw_parts):
        return "", "malformed_query"
    selectors = PUBLIC_SELECTORS.get((host, parts.path), {})
    kept, seen = [], set()
    dropped = False
    for (key, val), raw in zip(pairs, raw_parts, strict=True):
        lower = key.casefold()
        if re.fullmatch(r"utm_[a-z0-9_]{1,40}", lower) or lower in TRACKING:
            dropped = True
            continue
        if key in selectors:
            if key in seen:
                return "", "duplicate_selector"
            if not re.fullmatch(selectors[key], val):
                return "", "invalid_selector"
            seen.add(key)
            kept.append(raw)  # preserve functional URL encoding/order exactly
        elif SENSITIVE.search(key) or lower.startswith(("x-amz-", "x-goog-", "aws", "sig", "sas", "apikey")):
            return "", "sensitive_query"
        else:
            return "", "unapproved_query"
    # All selectors of a known route must be present if any functional
    # selector is present; a partial multi-key selector may select another page.
    if seen and seen != set(selectors):
        return "", "invalid_selector"
    # A known multi-key document detail route must not turn tracking-only
    # URLs into a purported document URL.
    if (len(selectors)>1 or (host,parts.path) in REQUIRED_DETAIL_ROUTES) and not seen:
        return "", "invalid_selector"
    safe = urlunsplit((parts.scheme, parts.netloc, parts.path, "&".join(kept), ""))
    return safe, ("selector_and_tracking" if kept and dropped else
                  "public_selector" if kept else "tracking_removed")


def public_url(value):
    return normalize_cache_url(value)[0]


def attempt_key(value):
    """Stable safe identity; blocked URLs are represented only by a digest."""
    safe = public_url(value)
    if safe:
        return safe
    raw = canonical_url(value) or (value if isinstance(value, str) else "")
    return "sha256:" + hashlib.sha256(raw.encode("utf-8", errors="replace")).hexdigest()
