"""Code-side guard for concrete actual cases; keywords route but never establish a case.

The semantic assessor chooses exact original-language fragments and code-owned passages.
Only hashes/offsets, scope and status are cached, not the quoted original fragments.
"""
import hashlib
import re
from .document_identity import org_key, valid_record, verify_publisher_proof
from .official_sources import identity_for_url

SCOPE={"specific_actual","general_program","planned_only","hypothetical","insufficient_case","unrelated_case"}
TIME_BASIS={"period","record_identifier"}
STATUS={"completed","observed","ongoing_executed"}
LITERALS={"actor":"actor","target":"target","period":"period","action":"action","outcome":"detail"}
HEX=re.compile(r"^[0-9a-f]{64}$")
GENERIC_KO=re.compile(r"^(?:(?:습지|생태계|환경|생물다양성|자연|사회|경제|문화|역사|과학|기술|예술|정책|학술|현장|전국|내륙|일반|기초|정밀|생태|하구|국내|해외|보전|복원|관리|보호|교육|연구|조사|사업|프로젝트|사례|프로그램|활동|지원|소개|실증|모니터링|실험|평가|현황|계획|개요|방법|결과|발전|기능|가치|의|및|과|와|에|대한)\s*)+$")
GENERIC_EN={"wetland","wetlands","marsh","ecosystem","ecosystems","ecology","environment","restoration","conservation","research","study","studies","project","projects","program","programme","survey","monitoring","case","cases","field","investigation","activities","activity","overview","introduction","general","plan","planning","management","policy","the","of","and","in","a","an","science","art","history","culture","technology","economic","social","study","research","implementation","information","basic","development","function","functions","importance","value","values"}
PERIOD=re.compile(r"\b(?:1[0-9]{3}|20[0-9]{2})\b|\b(?:[1-9]|1[0-9]|2[0-1])(?:st|nd|rd|th) century\b|(?:기원전\s*)?\d{1,4}\s*(?:년|세기)|(?:明治|大正|昭和|平成|令和)\s*\d+年|\d{3,4}年",re.I)
RECORD=re.compile(r"(?:(?:\b(?:case|record|archive|accession|catalogue|catalog|docket|no\.?|id)\s*[:#-]?\s*[A-Z]*[- ]?\d[\w./-]{2,}|\b(?:ART\d{9}|10\.\d{4,9}/[\w./-]+)\b)|(?:사건번호|기록번호|소장번호|등록번호|판결번호)\s*[:：]?\s*[\w.-]*\d[\w.-]{2,})",re.I)
EXECUTED=re.compile(r"\b(?:completed|conducted|combined|analysed|analyzed|compared|assessed|resurveyed|applied|implemented|restored|began|established|observed|measured|collected|undertook|evaluated|surveyed|installed|carried out|held|published|recorded|found|repaired|reconstructed|acquired|removed|returned|created|documented|enacted|issued|built|opened|exhibited|decided|detected|increased|decreased)\b|(?:완료했|완료됐|실시했|수행했|복원했|복원됐|설치했|개최했|발행했|관찰했|측정했|기록했|확인했|확인됐|조사했|조사됐|발견했|발견됐|증가했|감소했|지정됐|정했|건립했|개관했|진행 중|수행 중|진행되었|실시하였다|조사하였다|확인되었다|복원되었다|완료된|실시한|수행한|조사한|관찰한|측정한|확인된|발견된|결과 나타났|결과 나타났다|되었다|하였다|した|完了|実施した|確認された|已完成|开展了|发现了)",re.I)
OBSERVED=re.compile(r"\b(?:results?|findings?|found|observed|recorded|detected|increased|decreased|completed|restored|confirmed|revealed|created|showed|improved|reported|returned|opened|repaired|identified|documented|published|established|preserved|enacted|decided|issued|ongoing)\b|(?:결과|확인했|확인됐|확인된|증가했|감소했|관찰했|관찰된|발견했|발견된|복원했|복원된|복원됐|완료했|완료된|완료됐|구축했|구축된|기록했|기록된|진행 중|수행 중|나타났|발행했|발행된|지정됐|결정했|確認|結果|完了|已完成|发现了)",re.I)
FUTURE=re.compile(r"\b(?:will|would|expected to|aims? to|plans? to|proposed|planned|hypothetical|intends? to|expected outcome|potentially|could|may)\b|(?:예정|기대|목표로|계획|추진할|지원할|전망|가상|가정|가능성|수립 지원|정책 지원|하고자|目指す|予定|计划|预计|拟)",re.I)
# Bibliographic dates, copyright or references alone cannot establish an event time.
META_DATE=re.compile(r"\b(?:copyright|published online|publication date|received|accepted|accessed on|all rights reserved)\b|발행일|게시일|저작권|접수일|게재일|수정일",re.I)

def generic_name(value):
    v=" ".join(str(value or "").split())
    if not v or len(v)<3:return True
    if GENERIC_KO.fullmatch(v.replace(" ","")):return True
    tokens=re.findall(r"[A-Za-z]+",v.casefold())
    return bool(tokens and not re.search(r"[^\x00-\x7f]",v) and all(t in GENERIC_EN for t in tokens))

def official_alias_matches(doc,name):
    """Only aliases attached to current original verified publisher; not domain alone."""
    publisher=doc.get("publisher","")
    if org_key(name)==org_key(publisher) and bool(org_key(name)):
        return True
    reg=identity_for_url(doc.get("document_url") or doc.get("url",""))
    proof=doc.get("publisher_identity")
    return bool(reg and proof and org_key(publisher) in {org_key(x) for x in (reg[0],*reg[1])}
                and org_key(name) in {org_key(x) for x in (reg[0],*reg[1])}
                and verify_publisher_proof(doc,proof,publisher))

def literal_record(p,value,limit=160):
    if not isinstance(value,str) or not 3<=len(value.strip())<=limit or any(c in value for c in "\r\n\x00"):
        return None
    m=re.search(re.escape(value.strip()),p.text,re.I)
    if not m:return None
    return {"start":p.start+m.start(),"end":p.start+m.end(),
            "sha256":hashlib.sha256(m.group().encode()).hexdigest()}

# The model selects actual case evidence, not a newly worded claim.
# The following selectors only locate original text; they do not certify
# semantic relevance or causality. The model verdict and later claim review
# separately verify those. Never trim away a negation/future qualifier.
PASSAGE_FACT_FIELDS={"period","action","outcome"}
NONACTUAL=re.compile(r"\b(?:not yet|never|not (?:completed|conducted|implemented|restored|observed|measured|recorded)|no (?:actual|completed) (?:project|implementation|research))\b|아직.{0,15}(?:미완료|않았|못했)|미실시|미완료|未完成|未実施",re.I)
OBSERVED_FACT=re.compile(r"\b(?:found|observed|recorded|detected|increased|decreased|completed|restored|confirmed|revealed|created|showed|improved|reported|returned|opened|repaired|identified|documented|published|established|preserved|enacted|decided|issued|ongoing)\b|(?:확인했|확인됐|확인된|증가했|감소했|관찰했|관찰된|발견했|발견된|복원했|복원된|복원됐|완료했|완료된|완료됐|구축했|구축된|기록했|기록된|진행 중|수행 중|나타났|발행했|발행된|지정됐|결정했|確認|完了|已完成|发现了)",re.I)

def original_fact_span(text,field,time_basis="period"):
    """Return an original contiguous clause, or an explicit event year/record.
    Selected passages are bounded original windows; no model literal, invented
    date or numeric estimate is ever accepted in their place.
    """
    if not isinstance(text,str) or not text or field not in PASSAGE_FACT_FIELDS:return ""
    # Period may be a year/range or stable record in a selected actual-case
    # passage. Publication/metadata dates are not case-event dates.
    clauses=[v.strip() for v in re.split(r"(?<=[.!?;。！？；])\s+|(?<=[。！？；])",text) if v.strip()]
    for clause in clauses:
        if FUTURE.search(clause) or NONACTUAL.search(clause):continue
        if field=="period":
            if META_DATE.search(clause):continue
            cue=PERIOD if time_basis=="period" else RECORD if time_basis=="record_identifier" else None
            m=cue.search(clause) if cue else None
            if m and 3<=len(m.group())<=160:return m.group()
        else:
            cue=EXECUTED if field=="action" else OBSERVED_FACT
            # Preserve the full available clause, including qualifiers.
            # Original passages are <=240 chars, so no truncation is needed.
            if 3<=len(clause)<=240 and cue.search(clause):return clause
    return ""

def bind_case_identity(row,passes,doc):
    """One verifiable case identifier is enough; duplicate AI labels need not
    mirror a title verbatim. Never retain an ungrounded label as case evidence.
    A repaired label is an exact original span common to both proposed labels,
    within the two selected identity anchors, not a fuzzy document-wide match.
    """
    from .source_qualification import norm,sane
    name,target=row["name"],row["target"]
    if generic_name(name) or generic_name(target):return row,False,"generic_case_or_target"
    if not sane(name,160) or not sane(target,160):return row,False,"case_name_not_grounded"
    case_text=norm(passes["case"].text)
    named,targeted=norm(name),norm(target)
    if (named in case_text or (named in norm(doc["title"]) and targeted in case_text)) and literal_record(passes["target"],target):
        return row,False,""
    # A shorter common name may omit descriptive suffixes (e.g. project,
    # wetland, restoration). It must be visible in the source title or
    # in both selected identity anchors, and must not be a generic topic.
    a,b=named.split(),targeted.split()
    if not a or not b:return row,False,"case_name_not_grounded"
    def contains(hay,needle):
        return (" "+needle+" ") in (" "+hay+" ")
    common=[]
    # These words describe a class of sites/projects, not an identifier.
    descriptor=GENERIC_EN|set("national wildlife refuge natural reserve habitat area site river creek lake basin valley forest park field water control measures local regional pilot ecological environmental restoration region".split())
    for i in range(len(a)):
        for j in range(i+1,min(len(a),i+12)+1):
            phrase=" ".join(a[i:j])
            if not contains(targeted,phrase) or generic_name(phrase):continue
            if all(w in descriptor or w.isdecimal() for w in phrase.split()):continue
            # Single-token names only when at least one proposed label is
            # exactly that name; require title corroboration below.
            if j-i==1 and (phrase not in {named,targeted} or len(phrase)<3):continue
            if all(not c.isalpha() for c in phrase):continue
            common.append((j-i,len(phrase),phrase))
    for count,_,phrase in sorted(set(common),reverse=True):
        in_title=contains(norm(doc["title"]),phrase)
        in_both=all(contains(norm(passes[k].text),phrase) for k in ("case","target"))
        if not in_title and (count==1 or not in_both):continue
        for key in ("case","target"):
            p=passes[key]
            # Use the exact original spelling, punctuation and offsets.
            # Token equivalence permits hyphen/space and case changes only;
            # there is no approximate matching or translation guessing.
            tokens=list(re.finditer(r"[^\W_]+",p.text))
            words=phrase.split()
            for i in range(len(tokens)-len(words)+1):
                span=p.text[tokens[i].start():tokens[i+len(words)-1].end()]
                if norm(span)!=phrase or not 3<=len(span)<=160 or not literal_record(p,span):continue
                # Both identity slots are supported by this original passage.
                # Discard unsupported descriptive suffixes, not the proof.
                passes["case"]=passes["target"]=p
                return {**row,"name":span,"target":span},True,""
    return row,False,"case_name_not_grounded" if named not in norm(doc["title"]+" "+passes["case"].text) else "ungrounded_target"

def valid_specificity(proof,anchors,text=None,publisher_identity=None,metadata=None):
    if not isinstance(proof,dict) or set(proof)!={"scope","time_basis","action_status","literals"}:return False
    if proof["scope"]!="specific_actual" or proof["time_basis"] not in TIME_BASIS or proof["action_status"] not in STATUS:return False
    values=proof["literals"]
    if not isinstance(values,dict) or set(values)!=set(LITERALS):return False
    for field,anchor_key in LITERALS.items():
        row=values[field];a=anchors.get(anchor_key)
        if field=="actor" and isinstance(row,dict) and set(row)=={"issuer_identity_id","issuer_identity_sha256"}:
            if not isinstance(a,dict) or not re.fullmatch(r"i[0-9a-f]{16}",str(row["issuer_identity_id"])) or not HEX.fullmatch(str(row["issuer_identity_sha256"])):return False
            if publisher_identity is not None and (not valid_record(publisher_identity) or publisher_identity["id"]!=row["issuer_identity_id"] or publisher_identity["sha256"]!=row["issuer_identity_sha256"]):return False
            continue
        if field=="actor" and isinstance(row,dict) and set(row)=={"author_metadata_field","author_sha256"}:
            k=row["author_metadata_field"]
            if not isinstance(a,dict) or k not in {"citation_author","author","dc.creator","pdf_author"} or not HEX.fullmatch(str(row["author_sha256"])):return False
            if metadata is not None and not any(hashlib.sha256(v.encode()).hexdigest()==row["author_sha256"] for v in metadata.get(k,[]) if isinstance(v,str)):return False
            continue
        if not isinstance(row,dict) or set(row)!={"start","end","sha256"} or not isinstance(a,dict):return False
        lo,hi,h=row["start"],row["end"],row["sha256"]
        if (type(lo) is not int or type(hi) is not int or not a["start"]<=lo<hi<=a["end"]
                or not 3<=hi-lo<=(240 if field in PASSAGE_FACT_FIELDS else 160) or not isinstance(h,str) or not HEX.fullmatch(h)):return False
        if text is not None and (hi>len(text) or hashlib.sha256(text[lo:hi].encode()).hexdigest()!=h):return False
    return True

def concrete_evidence(row,passes,doc):
    """Return code-owned proof or neutral failure reason; no promotion by keywords."""
    if row["scope"]!="specific_actual":return {},"not_specific_actual_case"
    if row["time_basis"] not in TIME_BASIS or row["action_status"] not in STATUS:return {},"invalid_case_time_or_status"
    if generic_name(row["name"]) or generic_name(row["target"]):return {},"generic_case_or_target"
    if generic_name(row["actor"]):return {},"generic_actor"
    # A specific case identity must be tied to the body, not just a page title/menu.
    from .source_qualification import norm
    named=norm(row["name"]);target=norm(row["target"])
    if not named or (named not in norm(passes["case"].text) and not (named in norm(doc["title"]) and target in norm(passes["case"].text))):
        return {},"case_not_bound_to_body"
    literals={}
    for field,anchor in LITERALS.items():
        record=literal_record(passes[anchor],row[field],240 if field in PASSAGE_FACT_FIELDS else 160)
        if record is None and field=="actor" and row["role"]=="firsthand" and official_alias_matches(doc,row["actor"]) and official_alias_matches(doc,row["origin"]):
            # The original issuer brand can be outside the body. Actual responsibility/action
            # must still be documented in the body rather than inferred from the host.
            issuer=doc.get("publisher_identity")
            registry=identity_for_url(doc.get("document_url") or doc.get("url",""))
            # Allow a verified spelling variant literally visible in the original
            # actor passage, even when the reviewer returned the canonical name.
            literal_alias=bool(registry and any(re.search(re.escape(alias),passes["actor"].text,re.I)
                               for alias in (registry[0],*registry[1]) if len(alias)>=4))
            if valid_record(issuer) and (literal_alias or EXECUTED.search(passes["actor"].text)) and (re.search(r"\b(?:agency|service|district|partner|partnership|we|our|authority|institute)\b|기관|공동|주관|수행기관|직접|운영",passes["origin"].text,re.I) or EXECUTED.search(passes["origin"].text)):
                record={"issuer_identity_id":issuer["id"],"issuer_identity_sha256":issuer["sha256"]}
        if record is None and field=="actor" and row["role"]=="firsthand" and row["kind"] in {"primary_research","firsthand_reporting","primary_media","primary_document"} and org_key(row["actor"])==org_key(row["origin"]):
            # Original author/byline metadata plus actual first-person
            # action/observation. Neither a journal nor a byline alone proves it.
            if EXECUTED.search(passes["actor"].text) and re.search(r"\b(?:we|our|this study|the authors)\b|본 연구|우리 연구|研究者|本研究",passes["origin"].text,re.I):
                for k in ("citation_author","author","dc.creator","pdf_author"):
                    vals=doc.get("document_metadata",{}).get(k,[])
                    matched=next((v for v in vals if isinstance(v,str) and org_key(v)==org_key(row["actor"])),None)
                    if matched:
                        record={"author_metadata_field":k,"author_sha256":hashlib.sha256(matched.encode()).hexdigest()}
                        break
        if record is None:return {},"ungrounded_"+field
        literals[field]=record
    period_text=row["period"]
    if row["time_basis"]=="period" and (not PERIOD.search(period_text) or
            (META_DATE.search(passes["period"].text) and not EXECUTED.search(passes["period"].text))):
        return {},"case_period_not_event_specific"
    if row["time_basis"]=="record_identifier" and not RECORD.search(period_text):
        return {},"case_record_identifier_not_specific"
    if not EXECUTED.search(row["action"]) or (FUTURE.search(row["action"]) and not EXECUTED.search(row["action"])):
        return {},"action_not_executed"
    if not OBSERVED.search(row["outcome"]) or (FUTURE.search(row["outcome"]) and not OBSERVED.search(row["outcome"])):
        return {},"outcome_not_observed"
    # Avoid future-only prediction being promoted by a surrounding passage that
    # happens to contain an unrelated completed verb. Conservative if mixed.
    if FUTURE.search(row["action"]) or FUTURE.search(row["outcome"]):
        return {},"prospective_or_mixed_claim"
    if row["role"]=="firsthand" and not (official_alias_matches(doc,row["actor"]) or
            bool(norm(row["actor"]) in norm(passes["origin"].text)) or
            any(norm(row["actor"]) in norm(str(v)) for k,vals in doc.get("document_metadata",{}).items()
                if k in {"citation_author","author","dc.creator","pdf_author"} and isinstance(vals,list) for v in vals)):
        return {},"actor_origin_relationship_unverified"
    return {"scope":row["scope"],"time_basis":row["time_basis"],"action_status":row["action_status"],"literals":literals},""
