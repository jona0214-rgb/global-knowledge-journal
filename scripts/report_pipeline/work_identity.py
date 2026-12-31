"""Stable work-level identity distinct from URL, extract hash and search hints.

Only exact provider document routes, verified DOI metadata or a complete,
source-owned bibliographic tuple can identify a work. Candidate IDs may route
alias fallbacks, but do not donate classification/evidence to another URL.
"""
from __future__ import annotations
import hashlib
import json
import re
import unicodedata
from urllib.parse import parse_qsl,urlsplit,unquote
from .cache_url import public_url

DOI=re.compile(r"10\.\d{4,9}/[^\s<>\"']{1,200}",re.I)
KCI=re.compile(r"ART[0-9]{9}")
KEY=re.compile(r"(?:doi:10\.\d{4,9}/[^\s<>\"']{1,200}|kci:ART[0-9]{9}|bib:[0-9a-f]{64})")


def doi_key(value):
    if not isinstance(value,str):return ""
    v=value.strip()
    return 'doi:'+v.casefold() if DOI.fullmatch(v) else ''


def kci_key(url):
    # Only these exact public detail routes identify a KCI work. An arbitrary
    # arti_id parameter, mirror domain, unrelated query or malformed ID does not.
    safe=public_url(url)
    if not safe:return ''
    p=urlsplit(safe)
    routes={
        ('www.kci.go.kr','/kciportal/landing/article.kci'):'arti_id',
        ('kci.go.kr','/kciportal/landing/article.kci'):'arti_id',
        ('www.kci.go.kr','/kciportal/ci/sereArticleSearch/ciSereArtiView.kci'):'sereArticleSearchBean.artiId',
    }
    key=routes.get((p.hostname,p.path));pairs=parse_qsl(p.query)
    if key and len(pairs)==1 and pairs[0][0]==key and KCI.fullmatch(pairs[0][1]):return 'kci:'+pairs[0][1]
    return ''


def candidate_keys(candidate):
    keys=[];u=candidate.get('url','')
    k=kci_key(u)
    if k:keys.append(k)
    d=doi_key(candidate.get('expected_doi'))
    if not d:
        safe=public_url(u)
        if safe:
            p=urlsplit(safe)
            if p.hostname in {'doi.org','dx.doi.org'} and not p.query:d=doi_key(unquote(p.path.lstrip('/')))
    if d:keys.append(d)
    return tuple(dict.fromkeys(keys))


def _norm(v):
    return ' '.join(re.findall(r'[^\W_]+',unicodedata.normalize('NFKC',str(v)).casefold()))


def _values(meta,fields):
    for k in fields:
        vals=meta.get(k,[])
        if isinstance(vals,list) and vals and all(isinstance(v,str) for v in vals):return vals
    return []


def bibliographic_key(doc):
    meta=doc.get('document_metadata',doc.get('bibliographic_metadata',{}))
    if not isinstance(meta,dict):return ''
    titles=_values(meta,('citation_title','dc.title'))
    authors=_values(meta,('citation_author','dc.creator'))
    dates=_values(meta,('citation_publication_date','citation_date','dc.date','article:published_time'))
    venues=_values(meta,('citation_journal_title','dc.publisher','citation_publisher'))
    # Never title-only, never model-invented author/venue, never page title or
    # generic site/publisher. Exact normalized original bibliographic metadata.
    if not (titles and authors and dates and venues):return ''
    title=_norm(titles[0]);author_tuple=tuple(sorted(set(_norm(a) for a in authors)))
    year=re.search(r'\b(?:1[5-9]\d{2}|20\d{2})\b',dates[0]);venue=_norm(venues[0])
    if len(title)<12 or not author_tuple or any(len(a)<3 for a in author_tuple) or not year or len(venue)<3:return ''
    return 'bib:'+hashlib.sha256(json.dumps([title,author_tuple,year.group(),venue],ensure_ascii=False,separators=(',',':')).encode()).hexdigest()


def work_keys(doc):
    doi=doc.get('doi_check',{})
    if isinstance(doi,dict) and doi.get('status')=='crossref_no_linked_adverse_update':
        d=doi_key(doi.get('doi'))
    elif doc.get('doi_status')=='crossref_no_linked_adverse_update':d=doi_key(doc.get('doi'))
    else:d=''
    urls=[doc.get('url'),doc.get('document_url')]
    k=list(dict.fromkeys(key for url in urls if (key:=kci_key(url))))
    # Mismatched requested/final provider IDs are not proof of an alias.
    if len(k)>1:k=[]
    b=bibliographic_key(doc)
    return tuple(dict.fromkeys([x for x in (d,*k,b) if x]))


def entry_keys(entry):
    derived=work_keys(entry)
    saved=entry.get('work_identity_keys',[])
    if isinstance(saved,list):
        # Only a stored bibliographic digest may supplement stable provider
        # IDs on metadata-only checkpoint records. Revalidate it on fresh read.
        derived=tuple(dict.fromkeys([*derived,*[k for k in saved if isinstance(k,str) and re.fullmatch(r'bib:[0-9a-f]{64}',k)]]))
    return derived


def valid_saved_keys(entry):
    keys=entry.get('work_identity_keys')
    return (isinstance(keys,list) and len(keys)<=3
            and all(isinstance(k,str) and KEY.fullmatch(k) for k in keys) and len(set(keys))==len(keys)
            and tuple(keys)==entry_keys(entry))


def public_aliases(doc, extra=()):
    raw=doc.get('alternate_urls',[])
    urls=([*raw] if isinstance(raw,list) else [])+list(extra)
    excluded={public_url(doc.get('url')),public_url(doc.get('document_url'))}
    return list(dict.fromkeys(safe for u in urls if (safe:=public_url(u)) and safe not in excluded))[:4]


def equivalent_keys(a,b):
    a,b=set(a),set(b)
    if not a&b:return False
    if any(k.startswith(('doi:','kci:')) for k in a&b):return True
    # Bibliographic similarity cannot override conflicting strong identifiers.
    for prefix in ('doi:','kci:'):
        x={k for k in a if k.startswith(prefix)};y={k for k in b if k.startswith(prefix)}
        if x and y and not x&y:return False
    return True


def same_work(a,b):
    return equivalent_keys(work_keys(a),work_keys(b))


def same_entry(a,b):
    return equivalent_keys(entry_keys(a),entry_keys(b))

