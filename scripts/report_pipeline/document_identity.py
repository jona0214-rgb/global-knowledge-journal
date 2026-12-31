"""Bounded, non-executing document identity extraction, separate from claim text.

Keep only named attribution records and digests, not whole mastheads, contact
details, scripts, navigation or unrelated footer content.
"""
from __future__ import annotations

from collections import defaultdict
from html.parser import HTMLParser
import hashlib
import json
import re
from .text_integrity import usable_text
import unicodedata
from .official_sources import identity_for_url
from urllib.parse import urljoin, urlsplit

MAX_RECORDS=16
MAX_ZONE=12000
MAX_JSONLD=128000
VOID={"area","base","br","col","embed","hr","img","input","link","meta","param","source","track","wbr"}
STRUCTURE={"header","footer","nav"}
HEADINGS={"h1","h2","h3","h4","h5","h6"}
BLOCK={"p","div","section","article","li","br","tr","td","th","dt","dd","span"}|HEADINGS
BLOCKED={"style","noscript","svg","iframe","script"}
ORG_HINT=re.compile(r"학회|협회|협의회|연합|재단|센터|위원회|연구[원소]|공단|공사|대학|박물관|도서관|청|시청|신문|교육청|공원|(?:부|시|군|구)$|Society|Institute|University|Association|Council|Foundation|City Hall|Agency|Museum|Library|Department|Ministry|Press|Journal|Service|Survey|Convention|Administration|Bureau|Commission|District|Authority|Organization|Organisation",re.I)
CONTACT=re.compile(r"@|https?://|www\.|(?:\d[- .()]*){8,}|(?:대표자|개인정보|주소|연락처|전화|사업자등록|이메일|팩스|전화번호|hosting provider|hosted by|호스팅 제공자|web hosting)",re.I)
FIELD_STOP=re.compile(r"\s*(?:[|｜;\n]|(?:대표자|대표|사업자(?:등록)?번호|사업자고유번호|개인정보(?:보호책임자)?|소재지|사업장주소|주소|연락처|전화번호|전화|TEL|FAX|EMAIL|이메일|호스팅 제공자|All rights reserved|Copyright)\s*[:：]?)",re.I)
LABEL=re.compile(r"(?:(발행기관명|발행기관|발행처|발행자|발행인|운영기관|운영주체|법인명|상호명|기관명|publisher|operator)\s*[:：]\s*|(published by|operated by)\s+)",re.I)
COPY=re.compile(r"(?:copyright\s*(?:by\s+)?(?:[©ⓒ]|\(c\))?\s*|[©ⓒ]\s*)(?:\d{4}\s*(?:[-–]\s*\d{4}\s*)?)?(.{2,150})",re.I)
ATTR=re.compile(r"(원문\s*출처|자료\s*출처|출처|originally published by|original source|source)\s*[:：]\s*(.{2,150})",re.I)
ROLES={"journal","publisher","operator","rights_holder","site_label","cited_origin","article_origin"}
METHODS={"citation_journal_title","crossref_journal","dc.publisher","citation_publisher","crossref_publisher",
         "jsonld_publisher","html_meta_publisher","explicit_publisher","explicit_operator","copyright_holder","site_label_corroborated",
         "pdf_imprint","body_attribution","body_publisher_passage","official_site_brand"}
METHOD_ROLE={
 "citation_journal_title":{"journal"},"crossref_journal":{"journal"},
 "dc.publisher":{"publisher"},"citation_publisher":{"publisher"},"crossref_publisher":{"publisher"},
 "jsonld_publisher":{"publisher"},"html_meta_publisher":{"publisher"},"explicit_publisher":{"publisher"},"explicit_operator":{"operator"},
 "copyright_holder":{"rights_holder"},"site_label_corroborated":{"site_label"},"official_site_brand":{"site_label"},
 "pdf_imprint":{"publisher","operator"},"body_attribution":{"cited_origin","article_origin"},
 "body_publisher_passage":{"publisher"},
}
HEX=re.compile(r"^[a-f0-9]{64}$")


def norm(text):
    return " ".join(re.findall(r"[^\W_]+",unicodedata.normalize("NFKC",str(text)).casefold()))


def org_key(name):
    # Strip legal wrappers but do not merge distinct organization names.
    value=unicodedata.normalize("NFKC",str(name)).casefold().strip()
    value=re.sub(r"^(?:\(\s*(?:사|재|주)\s*\)|㈔|㈜|사단법인|재단법인|주식회사)\s*","",value)
    return re.sub(r"[^\w]","",value)


def clean_name(value):
    if not isinstance(value,str):return ""
    value=" ".join(value.split()).strip(" |:：,;–—.")
    if not usable_text(value) or not 2<=len(value)<=120 or CONTACT.search(value) or any(c in value for c in "<>\x00\r\n"):
        return ""
    if norm(value) in {"home","login","unknown","untitled","error","website","all rights reserved","copyright","홈","로그인"}:
        return ""
    if re.fullmatch(r"[\w.-]+\.[a-z]{2,8}",value,re.I):return ""
    if not any(c.isalpha() for c in value):return ""
    return value


def make_record(name,role,method):
    name=clean_name(name)
    if not name or role not in ROLES or method not in METHODS or role not in METHOD_ROLE[method]:return None
    digest=hashlib.sha256(json.dumps([name,role,method],ensure_ascii=False,separators=(",",":")).encode()).hexdigest()
    return {"name":name,"role":role,"method":method,"sha256":digest,"id":"i"+digest[:16]}


def valid_record(r):
    if not isinstance(r,dict) or set(r)!={"name","role","method","sha256","id"}:return False
    try:return make_record(r["name"],r["role"],r["method"])==r
    except (TypeError,ValueError):return False


def _dedup(records):
    return list({r["id"]:r for r in records if valid_record(r)}.values())[:MAX_RECORDS]


UTILITY_TITLE=re.compile(r"^(?:개인정보\s*(?:처리|취급)\s*방침|개인정보보호정책|이용\s*약관|쿠키\s*(?:정책|설정)|privacy (?:policy|notice|statement)|terms (?:of use|of service)|cookie (?:policy|settings|preferences))$",re.I)
UTILITY_PATH=re.compile(r"(?:privacy|personal.?information|terms|cookie|policy|약관|개인정보)",re.I)

def utility_title(value,url=""):
    """A policy can be an actual requested original; a policy dialog is not a building title."""
    return bool(UTILITY_TITLE.fullmatch(" ".join(str(value or "").split())) and not UTILITY_PATH.search(urlsplit(url or "").path+"?"+urlsplit(url or "").query))

def overlay_region(tag,attrs):
    """Only explicit dialogs or conventional UI overlay container markers.
    Shared by text and heading/identity extraction. Never execute page CSS/JS.
    """
    if tag=="dialog" or str(attrs.get("role","")).casefold() in {"dialog","alertdialog"} or str(attrs.get("aria-modal","")).casefold()=="true":return True
    parts=re.split(r"\s+",str(attrs.get("id", ""))+" "+str(attrs.get("class", "")))
    # CSS utility frameworks often mark a privacy dialog with class="hidden"
    # and a camelCase modal ID, not the HTML hidden attribute.
    for part in parts:
        token=re.sub(r"([a-z0-9])([A-Z])",r"\1-\2",part).casefold()
        if re.search(r"(?:^|[-_])(?:privacy|policy|terms|cookie)(?:[-_][a-z0-9]+){0,3}[-_](?:modal|popup|dialog|overlay)(?:$|[-_])",token):return True
    if "hidden" in parts and "fixed" in parts and any("modal" in part.casefold() or "dialog" in part.casefold() for part in parts):return True
    return any(re.fullmatch(r"(?:modal|popup|layer[_-]?pop(?:up)?|layer[_-]?popup|popup[_-]?layer|pop[_-]?wrap|cookie[_-]?(?:banner|consent))(?:[_-](?:wrap|wrapper|container|dialog|content|body|box|window|overlay|privacy|policy|terms|[0-9]+))?",p.casefold()) or re.fullmatch(r"(?:privacy|terms|cookie)[_-](?:modal|popup|dialog|layer)(?:[_-]\w+)?",p.casefold()) for p in parts)

def structural_region(tag,attrs):
    """Only obvious site chrome, not arbitrary article divs."""
    if tag in STRUCTURE:return tag
    role=str(attrs.get("role","")).casefold()
    if role=="banner":return "header"
    if role=="contentinfo":return "footer"
    if role=="navigation":return "nav"
    tokens=re.split(r"\s+",str(attrs.get("id",""))+" "+str(attrs.get("class","")))
    keys={x.casefold() for x in tokens}
    if keys&{"footer","ft","copyright","footer_wrap","footer-wrap","site-footer","site_footer","footerwrap"} or any(k.startswith(("footer_","footer-","ft_","ft-")) for k in keys):return "footer"
    if keys&{"header","hd","masthead","logo","header_wrap","header-wrap","site-header","site_header","headerwrap"}:return "header"
    return ""


def _privacy_cut(value):
    value=FIELD_STOP.split(value,maxsplit=1)[0]
    value=re.split(r"\s*\(\s*https?://|\s+https?://",value,maxsplit=1)[0] if re.search(r"https?://",value) else value
    # A trailing address/zip code or year is not a portion of the organization name.
    value=re.split(r"\s+\(?\d{5}\)?(?:\s|$)|\s*,\s*\d{4}\b",value,maxsplit=1)[0]
    return clean_name(value)


def labelled_records(text, *, pdf=False):
    rows=[]
    matches=list(LABEL.finditer(text))[:40]
    for i,m in enumerate(matches):
        end=min(m.end()+150,matches[i+1].start() if i+1<len(matches) else len(text))
        label=(m.group(1) or m.group(2)).casefold()
        value=_privacy_cut(text[m.end():end])
        explicit=label in {"발행기관명","발행기관","발행처","발행자","발행인","published by","publisher"}
        role="publisher" if explicit else "operator"
        method="pdf_imprint" if pdf else "explicit_publisher" if explicit else "explicit_operator"
        r=make_record(value,role,method)
        if r:rows.append(r)
    return rows


def origin_records(body):
    """Only explicitly attributed names; never infer origin from arbitrary body mentions."""
    results=[]
    # Preserve real paragraph breaks. Only retain concise attributed names,
    # not surrounding text, URLs or contact data.
    lines=[line.strip() for line in body.splitlines() if line.strip()]
    for i,line in enumerate(lines):
        for m in ATTR.finditer(line):
            value=_privacy_cut(m.group(2).strip(" <>"))
            if not value:continue
            label=m.group(1).casefold()
            whole=("원문" in label or label.startswith("original") or
                   (i>=max(0,len(lines)-4) and m.start()<12 and re.match(r"^\s*[<(\[]?\s*(?:출처|source)\s*[:：]",line,re.I)))
            r=make_record(value,"article_origin" if whole else "cited_origin","body_attribution")
            if r:results.append(r)
    return _dedup(results)


class IdentityParser(HTMLParser):
    def __init__(self, document_url=""):
        super().__init__(convert_charrefs=True)
        self.document_url=document_url
        self.stack=[];self.zones=defaultdict(list);self.sizes=defaultdict(int)
        self.headings=defaultdict(list);self.title=[];self.hints=[];self.ld=[];self.ld_current=[];self.explicit_meta=[]
    def _add(self,zone,value):
        if self.sizes[zone]<MAX_ZONE:
            value=value[:MAX_ZONE-self.sizes[zone]]
            self.zones[zone].append(value);self.sizes[zone]+=len(value)
    def handle_starttag(self,tag,attrs):
        a=dict(attrs)
        parent=self.stack[-1] if self.stack else ("",False,"","",False)
        hidden=parent[1] or overlay_region(tag,a) or "hidden" in a or str(a.get("aria-hidden","")).lower()=="true" or bool(re.search(r"display\s*:\s*none|visibility\s*:\s*hidden",str(a.get("style","")),re.I))
        ld=not hidden and tag=="script" and str(a.get("type","")).casefold()=="application/ld+json"
        blocked=hidden or (tag in BLOCKED and not ld)
        if tag=="script" and ld:self.ld_current=[]
        zone=structural_region(tag,a) or parent[2]
        if tag=="a" and not zone and identity_for_url(self.document_url):
            try:
                href=urlsplit(urljoin(self.document_url,str(a.get("href",""))))
                host=urlsplit(self.document_url).hostname
                if href.scheme=="https" and (href.hostname==host or (identity_for_url(href.geturl()) and identity_for_url(href.geturl())[0]==identity_for_url(self.document_url)[0])) and href.path in {"","/"} and not href.query and not href.fragment:
                    zone="header"
                    if a.get("aria-label") and not blocked:self._add(zone,str(a["aria-label"])[:160]+"\n")
            except ValueError:pass
        if zone=="nav":zone="header"
        heading=tag if tag in HEADINGS and not zone else parent[3]
        if not blocked and not ld:
            if tag=="meta":
                key=(a.get("name") or a.get("property") or a.get("itemprop") or "").casefold()
                if key in {"application-name","og:site_name","og:title","dc.title","title"} and a.get("content") and len(self.hints)<12:
                    self.hints.append(str(a["content"])[:200])
                if key=="publisher" and any(t[0]=="head" for t in self.stack) and len(self.explicit_meta)<4:
                    r=make_record(a.get("content"),"publisher","html_meta_publisher")
                    if r:self.explicit_meta.append(r)
            if tag=="img" and zone and a.get("alt"):
                self._add(zone,str(a["alt"])[:160]+"\n")
            if zone and tag in BLOCK:self._add(zone,"\n")
        if tag not in VOID:self.stack.append((tag,blocked,zone,heading,ld or parent[4]))
    def handle_endtag(self,tag):
        idx=next((i for i in range(len(self.stack)-1,-1,-1) if self.stack[i][0]==tag),None)
        if idx is None:return
        _,blocked,zone,heading,ld=self.stack[idx]
        if tag=="script" and ld:
            text="".join(self.ld_current)
            if len(text)<=MAX_JSONLD and len(self.ld)<8:self.ld.append(text)
            self.ld_current=[]
        if not blocked and zone and tag in BLOCK:self._add(zone,"\n")
        if tag in HEADINGS and not zone and not blocked:self.headings[tag].append("\n")
        del self.stack[idx:]
    def handle_data(self,data):
        if not self.stack:return
        tag,blocked,zone,heading,ld=self.stack[-1]
        if blocked:return
        if ld:
            if sum(map(len,self.ld_current))<MAX_JSONLD:self.ld_current.append(data[:MAX_JSONLD])
            return
        if tag=="title":self.title.append(data[:200])
        elif zone:self._add(zone,data)
        elif heading and sum(map(len,self.headings[heading]))<1000:self.headings[heading].append(data)

    def heading(self):
        for rank in ("h1","h2","h3","h4","h5","h6"):
            candidates=list(dict.fromkeys(" ".join(x.split()) for x in "".join(self.headings[rank]).splitlines()
                         if 3<=len(" ".join(x.split()))<=180 and norm(x) not in {"home","로그인","홈","메뉴","자료마당"} and not utility_title(x,self.document_url)))
            if candidates:return candidates[0] if len(candidates)==1 else ""
        return ""

    def records(self, document_url="", evidence_out=None):
        zones={k:"".join(v) for k,v in self.zones.items()}
        joined="\n".join(zones.values())
        # Bounded masthead/footer lines. Preserve separators so addresses and
        # contact details cannot become identities.
        rows=self.explicit_meta+labelled_records(joined)
        for m in COPY.finditer(joined):
            value=_privacy_cut(m.group(1))
            r=make_record(value,"rights_holder","copyright_holder")
            if r:rows.append(r)
        # A title or application-name is only a hint until the literal name is
        # independently corroborated by visible site chrome.
        for hint in ["".join(self.title),*self.hints[:10]]:
            for candidate in re.split(r"\s+[|｜–—»]\s+|\s+[-:]\s+",hint):
                name=clean_name(candidate)
                org_shaped=bool(name and (re.search(r"(?:학회|협회|협의회|연합|재단|센터|위원회|연구[원소]|공단|공사|대학|박물관|도서관|청|시청|신문|교육청|(?:부|시|군|구))$",name)
                    or re.search(r"(?:Society|Institute|University|Association|Council|Foundation|City Hall|Agency|Museum|Library|Department|Ministry|Press|Journal|Service|Survey|Convention|Administration|Bureau|Commission|District|Authority|Organization|Organisation)$",name,re.I)))
                if org_shaped and org_key(name) and org_key(name) in org_key(joined):
                    r=make_record(name,"site_label","site_label_corroborated")
                    if r:rows.append(r)
        # The exact reviewed official host must independently agree with visible brand
        # and page/site title signals. Never promote arbitrary body mentions or a domain alone.
        registry=identity_for_url(document_url)
        if registry:
            canonical,aliases=registry
            names=list(dict.fromkeys((canonical,*aliases)))
            def includes(value,alias):
                n=norm(alias);v=norm(value)
                return bool(n and (v==n or re.search(r"(?<!\w)"+re.escape(n)+r"(?!\w)",v)))
            title_signals=["".join(self.title),*self.hints]
            # Exact visible brand in chrome (including image alt); strong full
            # official name in chrome can stand with the reviewed host.
            full_names=[a for a in names if len(norm(a))>=10 and includes(joined,a)]
            title_names=[a for a in names if any(includes(t,a) for t in title_signals) and includes(joined,a)]
            matched=next(iter(full_names or title_names),"")
            if matched:
                r=make_record(canonical,"site_label","official_site_brand")
                if r:
                    # Explicit metadata/publisher responsibility stays higher priority.
                    rows=[x for x in rows if not (x["role"]=="site_label" and org_key(x["name"]) in {org_key(a) for a in names})]
                    rows.insert(0,r)
                    if evidence_out is not None:
                        evidence_out.update({"identity_id":r["id"],"alias":matched,
                            "signal":"visible_full_name" if full_names else "title_and_visible_brand",
                            "evidence_sha256":hashlib.sha256(norm(matched).encode()).hexdigest(),
                            "chrome_sha256":hashlib.sha256(norm(joined).encode()).hexdigest()})
        heading=self.heading()
        title=" ".join(self.title)
        def visit(obj,depth=0):
            if depth>8 or len(rows)>40:return
            if isinstance(obj,list):
                for x in obj[:50]:visit(x,depth+1)
            elif isinstance(obj,dict):
                types=obj.get("@type",[])
                types=types if isinstance(types,list) else [types]
                headline=str(obj.get("headline") or obj.get("name") or "")
                # Use document-specific, title-bound JSON-LD publisher, not arbitrary Organization records
                # or unrelated articles in a recommendation carousel.
                doc_type=any(isinstance(t,str) and t.split("/")[-1] in {"Article","NewsArticle","ScholarlyArticle","Report","BlogPosting","TechArticle","WebPage"} for t in types)
                h=norm(headline)
                tied=bool(h and any(h==norm(t) or (len(h)>=6 and h in norm(t)) for t in (title,heading) if t))
                if doc_type and tied and isinstance(obj.get("publisher"),dict):
                    r=make_record(obj["publisher"].get("name"),"publisher","jsonld_publisher")
                    if r:rows.append(r)
                if "@graph" in obj:visit(obj["@graph"],depth+1)
        for raw in self.ld:
            try:visit(json.loads(raw))
            except (ValueError,TypeError,RecursionError):pass
        return _dedup(rows)


def html_identity(raw_text, document_url="", evidence_out=None):
    p=IdentityParser(document_url)
    p.feed(raw_text)
    return p.records(document_url,evidence_out),p.heading()


def metadata_records(doc):
    """Source-owned bibliographic metadata plus separately extracted identity records."""
    meta=doc.get("document_metadata",{});doi=doc.get("doi_check",{})
    rows=[]
    for values,role,method in ((meta.get("citation_journal_title"),"journal","citation_journal_title"),
        (doi.get("journal"),"journal","crossref_journal"),(meta.get("dc.publisher"),"publisher","dc.publisher"),
        (meta.get("citation_publisher"),"publisher","citation_publisher"),(doi.get("publisher"),"publisher","crossref_publisher")):
        for name in (values if isinstance(values,list) else [values])[:2]:
            r=make_record(name,role,method)
            if r:rows.append(r)
    extracted=meta.get("identity_records",[])
    if isinstance(extracted,list):
        for r in extracted:
            if not valid_record(r):continue
            if r["method"]=="official_site_brand":
                registration=identity_for_url(doc.get("document_url",""))
                proof=meta.get("official_identity_evidence",{})
                if not registration or r["name"]!=registration[0] or not isinstance(proof,dict):continue
                alias=proof.get("alias","")
                if (alias not in (registration[0],*registration[1]) or proof.get("identity_id")!=r["id"]
                        or proof.get("signal") not in {"visible_full_name","title_and_visible_brand"}
                        or not isinstance(proof.get("chrome_sha256"),str) or not HEX.fullmatch(proof["chrome_sha256"])
                        or proof.get("evidence_sha256")!=hashlib.sha256(norm(alias).encode()).hexdigest()):continue
            rows.append(r)
    return _dedup([r for r in rows if r["role"] not in {"cited_origin","article_origin"}])[:10]+_dedup([r for r in rows if r["role"] in {"cited_origin","article_origin"}])[:6]


def publisher_proof(doc):
    """Choose a uniquely verified strong identity; separate journal/publisher/operator."""
    candidates=metadata_records(doc)
    for role in ("journal","publisher","operator","rights_holder","site_label"):
        records=[r for r in candidates if r["role"]==role]
        if not records:continue
        groups={org_key(r["name"]) for r in records}
        if len(groups)>1:
            # Only reconcile known aliases of the exact registered host with
            # an actual verified brand record; true contradictory names fail.
            registry=identity_for_url(doc.get("document_url",""))
            official=next((r for r in candidates if r["method"]=="official_site_brand"),None)
            if not (registry and official and groups<={org_key(a) for a in (registry[0],*registry[1])}):
                return None,"publisher_identity_conflict"
            return official,""
        if role in {"operator","rights_holder","site_label"}:
            brand=next((r for r in candidates if r["method"]=="official_site_brand"),None)
            registry=identity_for_url(doc.get("document_url",""))
            if brand and registry and groups<={org_key(a) for a in (registry[0],*registry[1])}:
                return brand,""
        if role=="rights_holder":
            # Copyright alone is not enough unless it explicitly names an
            # accountable organization, not a web domain or a person.
            records=[r for r in records if ORG_HINT.search(r["name"])]
            if not records:continue
        return records[0],""
    return None,""


def source_origins(doc):
    return [r for r in metadata_records(doc) if r["role"] in {"cited_origin","article_origin"}]


def valid_publisher_proof(proof,publisher):
    return valid_record(proof) and proof["role"] not in {"cited_origin","article_origin"} and proof["name"]==publisher


def body_publisher_label_present(text):
    words=norm(text)
    labels=("발행기관","발행처","발행자","발행인","운영기관","법인명","상호명","published by","publisher","operated by")
    return any(re.search(r"(?<!\w)"+re.escape(label)+r"\s+\w",words) for label in labels)


def body_publisher_is_explicit(publisher,text):
    # Exact verified name must follow an explicit document publisher/imprint
    # label, not just an organization cited elsewhere in the article.
    if not clean_name(publisher) or not norm(publisher):
        return False
    words=norm(text);name=norm(publisher)
    labels=("발행기관","발행처","발행자","발행인","운영기관","법인명","상호명","published by","publisher","operated by")
    return any(re.search(r"(?<!\w)"+re.escape(label)+r"\s+"+re.escape(name)+r"(?!\w)",words) for label in labels)


def verify_publisher_proof(doc,proof,publisher):
    if not valid_publisher_proof(proof,publisher):return False
    selected,error=publisher_proof(doc)
    if proof["method"]=="body_publisher_passage":
        # The original body digest must also match wherever this is used.
        return not error and selected is None and body_publisher_is_explicit(publisher,doc.get("document_text",""))
    return not error and selected==proof
