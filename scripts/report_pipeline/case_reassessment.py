"""Bounded independent case-role and original-study reassessment.
Candidate ranking is only a routing heuristic. A real case requires an explicit
semantic verdict plus exact code-owned passages from an already qualified original.
No search or core eligibility decision is performed here.
"""
from __future__ import annotations

import hashlib
import json
import re
from collections import Counter
from .case_evidence import PRIMARY, SECONDARY, empty_case, has_case, valid_case
from .document_identity import org_key, valid_record
from .passage_index import PassageIndex, ReviewResponseError
from .source_documents import GAP, MAX_TEXT, SOURCE_KINDS
from .source_search_policy import case_lead_title
from .source_qualification import norm, sane

MAX_REVIEW_REQUESTS=2
MAX_REVIEW_DOCUMENTS=6
MAX_PER_REQUEST=3
MAX_REVIEW_CHARS=12000
PER_DOCUMENT_CHARS=2000
HEX=re.compile(r"^[0-9a-f]{64}$")
CASE=re.compile(r"\b(?:case study|project|restoration|field study|trial|program|experiment|survey|monitoring|investigation|implementation|exhibition|ruling|archive)\b|사업|사례|복원|연구|실증|현장|관측|판결|조사|프로젝트|事例|調査|实验|恢复",re.I)
ACTION=re.compile(r"\b(?:completed|conducted|implemented|restored|began|established|observed|measured|collected|undertook|evaluated|surveyed|installed|carried out|held|published)\b|완료|실시|진행|수행|복원|관찰|측정|설치|개최|확인|조사|판결|実施|観察|进行|开展",re.I)
ORIGIN=re.compile(r"\b(?:we|our team|our study|the authors|partnership|partner|researchers|scientists|agency|district|service|department|commission|institute|joint|managed|conducted|collected|implemented)\b|본 연구|우리 연구|연구진|조사단|공동|주관|수행기관|실시|추진|직접|운영|관리|調査|研究者|本研究",re.I)
METHOD=re.compile(r"\b(?:methods?|methodology|sampling|sampled|transects?|quadrats?|measured|measurements?|collected|field campaign|experiment|surveyed|observations?|protocol)\b|연구방법|연구 방법|조사 방법|측정|채집|표본|실험|관측|현장 조사|분석 방법|方法|測定|调查方法",re.I)
RESULT=re.compile(r"\b(?:results?|findings?|found|observed|recorded|detected|increased|decreased|measured|completed|restored|confirmed|revealed)\b|연구 결과|조사 결과|분석 결과|결과|확인|증가|감소|관찰|발견|복원|完了|結果|发现",re.I)
YEAR=re.compile(r"\b(?:18|19|20)\d{2}\b|\d{1,2}월|\d{4}년")
REASONS={"case_confirmed","primary_study_confirmed","no_actual_case","insufficient_case","unrelated_case","not_original"}
FIELDS={"kind","role","name","origin","reason","case_id","origin_id","detail_id","methods_id","results_id"}
ANCHORS={"case_id":"case","origin_id":"origin","detail_id":"detail","methods_id":"methods","results_id":"results"}

def new_budget():
    return {"remaining_requests":MAX_REVIEW_REQUESTS,"remaining_documents":MAX_REVIEW_DOCUMENTS,
            "remaining_chars":MAX_REVIEW_CHARS,"seen":set()}

def source_key(doc):
    return (doc.get("document_sha256"),doc.get("document_url") or doc.get("url"))

def core_ready(doc):
    return (isinstance(doc.get("document_text"),str) and bool(doc.get("publisher_identity"))
            and doc.get("kind") in SOURCE_KINDS and valid_case(doc.get("case_evidence",empty_case()),doc.get("kind"))
            and hashlib.sha256(doc["document_text"].encode()).hexdigest()==doc.get("document_sha256"))

def rank_score(doc):
    title=doc.get("title","");body=doc.get("document_text","")
    t=bool(case_lead_title(title) or CASE.search(title))
    strong=bool(CASE.search(body) and ACTION.search(body))
    methods=bool(METHOD.search(body) and RESULT.search(body) and ORIGIN.search(body))
    if not (t and strong or methods and strong):
        return 0
    return 4*int(t)+3*int(methods)+2*int(strong)+int(doc.get("kind") in PRIMARY)+int(bool(YEAR.search(body)))

def pick_documents(documents,budget):
    if budget["remaining_requests"]<1 or budget["remaining_documents"]<1 or budget["remaining_chars"]<240:
        return []
    candidates=[d for d in documents if core_ready(d) and d.get("case_evidence",{}).get("role","context")!="firsthand"
                and source_key(d) not in budget["seen"] and rank_score(d)>0]
    return sorted(candidates,key=rank_score,reverse=True)[:min(MAX_PER_REQUEST,budget["remaining_documents"],budget["remaining_chars"]//PER_DOCUMENT_CHARS or 1)]

def schema(keys):
    s={"type":"string"}
    row={"type":"object","additionalProperties":False,"properties":{
        "kind":{"type":"string","enum":sorted(SOURCE_KINDS)},
        "role":{"type":"string","enum":["context","firsthand","secondary"]},
        "name":s,"origin":s,"reason":{"type":"string","enum":sorted(REASONS)},
        **{key:s for key in ANCHORS}},"required":sorted(FIELDS)}
    return {"type":"object","additionalProperties":False,"properties":{"sources":{
        "type":"object","additionalProperties":False,"properties":{k:{"$ref":"#/$defs/row"} for k in keys},"required":list(keys)}},
        "required":["sources"],"$defs":{"row":row}}

def anchor_record(p):
    return {"start":p.start,"end":p.end,"sha256":p.sha256}

def proof_valid(proof,kind,case,text=None,*,allow_deselected=False):
    if proof=={}:return True  # existing initial-case path remains independently validated
    if not isinstance(proof,dict) or set(proof)!={"version","old_kind","kind","case","anchors"} or type(proof["version"]) is not int or proof["version"]!=1:
        return False
    if (proof["kind"]!=kind or proof["old_kind"] not in SOURCE_KINDS or not valid_case(proof["case"],kind)
            or (proof["case"]!=case and not (allow_deselected and case==empty_case()))):
        return False
    role=proof["case"]["role"];anchors=proof["anchors"]
    if not isinstance(anchors,dict) or not set(anchors)<={"case","origin","detail","methods","results"}:return False
    required={"case","origin","detail"} if role!="context" else set()
    if kind=="primary_research" and (proof["old_kind"]!=kind or role=="firsthand"):
        required|={"methods","results"}
    if kind!=proof["old_kind"] and kind!="primary_research" and role!="firsthand":return False
    if kind!=proof["old_kind"] and kind not in PRIMARY:return False
    if role=="context" and kind==proof["old_kind"]:return False
    if set(anchors)!=required:return False
    if "methods" in required and anchors["methods"]==anchors["results"]:return False
    for a in anchors.values():
        if not isinstance(a,dict) or set(a)!={"start","end","sha256"}:return False
        lo,hi,digest=a["start"],a["end"],a["sha256"]
        if (type(lo) is not int or type(hi) is not int or not 0<=lo<hi<=MAX_TEXT or not 45<=hi-lo<=240
                or not isinstance(digest,str) or not HEX.fullmatch(digest)):return False
        if text is not None and (hi>len(text) or GAP.strip() in text[lo:hi] or hashlib.sha256(text[lo:hi].encode()).hexdigest()!=digest):return False
    return True

class CaseReviewPacket:
    def __init__(self,documents,topic,char_limit=MAX_REVIEW_CHARS):
        self.index=PassageIndex(documents)
        self.packet={};self.shown=set();self.chars=0
        for key,doc in self.index.documents.items():
            title=doc["title"]
            words={w for w in norm(title).split() if len(w)>=4 and w not in {"project","restoration","study","wetland","wetlands","research","report","initial","responses","functions"}}
            passages=self.index.by_source[key]
            def relevance(p):
                t=norm(p.text);return min(4,sum(w in t for w in words))
            def order(regex):
                return sorted((p for p in passages if regex.search(p.text)),key=lambda p:(-relevance(p),-int(bool(CASE.search(p.text))),-int(bool(ACTION.search(p.text))),p.start))
            groups=[order(CASE),order(ORIGIN),order(METHOD),order(RESULT),order(YEAR)]
            # Round-robin the top exact case, responsibility, method, outcome and dates.
            chosen=[];size=0;cap=min(PER_DOCUMENT_CHARS,max(0,char_limit-self.chars))
            for i in range(max(map(len,groups),default=0)):
                for group in groups:
                    if i>=len(group):continue
                    p=group[i]
                    if p in chosen or size+len(p.text)>cap:continue
                    if any(min(p.end,q.end)-max(p.start,q.start)>.75*min(len(p.text),len(q.text)) for q in chosen):continue
                    chosen.append(p);size+=len(p.text)
                if size+45>cap:break
            if not chosen:continue
            self.chars+=size
            self.shown.update(p.id for p in chosen)
            meta=doc.get("document_metadata",{})
            self.packet[key]={"title":title,"publisher":doc["publisher"],"prior_kind":doc["kind"],
              "prior_case":doc.get("case_evidence",empty_case()),"source_origins":doc.get("source_origins",[]),
              "authors":{k:[str(v)[:120] for v in meta[k][:6]] for k in ("citation_author","author","dc.creator","pdf_author") if isinstance(meta.get(k),list)},
              "passages":[[p.id,p.text] for p in sorted(chosen,key=lambda x:x.start)]}
    def evaluate(self,verdict):
        rows=verdict.get("sources",{}) if isinstance(verdict,dict) else {}
        if not isinstance(rows,dict) or set(rows)!=set(self.packet):
            self.last_diagnostics={}
            return [],{"invalid_case_response_coverage":1}
        changes=[];reasons=Counter();self.last_diagnostics={}
        for key,row in rows.items():
            doc=self.index.documents[key];old=doc["kind"]
            def reject(reason):
                reasons[reason]+=1
                self.last_diagnostics.setdefault(key,[]).append(reason)
            if not isinstance(row,dict) or set(row)!=FIELDS or not all(isinstance(v,str) for v in row.values()) or row["reason"] not in REASONS:
                reject("invalid_case_row");continue
            case={"role":row["role"],"name":row["name"],"origin":row["origin"]};kind=row["kind"]
            if not valid_case(case,kind) or (kind!=old and kind not in PRIMARY):
                reject("invalid_case_role_or_kind");continue
            if case["role"]=="context" and kind==old:
                if any(row[k] for k in ANCHORS) or row["reason"] in {"case_confirmed","primary_study_confirmed"}:reject("inconsistent_context")
                else:reject(row["reason"])
                continue
            if case["role"]!="context" and row["reason"]!="case_confirmed":
                reject("case_reason_inconsistent");continue
            if case["role"]=="context" and (kind!="primary_research" or row["reason"]!="primary_study_confirmed"):
                reject("unsupported_kind_change");continue
            if kind!=old and kind!="primary_research" and case["role"]!="firsthand":
                reject("unsupported_kind_change");continue
            needed={"case_id","origin_id","detail_id"} if case["role"]!="context" else set()
            if kind=="primary_research" and (old!=kind or case["role"]=="firsthand"):
                needed|={"methods_id","results_id"}
            if {k for k in ANCHORS if row[k]}!=needed:
                reject("missing_or_extra_case_anchors");continue
            try:passes={ANCHORS[k]:self.index.resolve(key,row[k],field="case_reassessment",allowed_ids=self.shown) for k in needed}
            except ReviewResponseError as exc:reject(exc.code);continue
            if (case["role"]=="firsthand" or kind!=old) and any(valid_record(x) and x["role"]=="article_origin" and org_key(x["name"])!=org_key(doc["publisher"]) for x in doc.get("source_origins",[])):
                reject("reposted_original");continue
            if case["role"]!="context":
                texts=" ".join(p.text for p in passes.values())
                if not sane(case["name"],160) or len(norm(case["name"]))<3 or norm(case["name"]) not in norm(doc["title"]+" "+passes["case"].text):
                    reject("case_name_not_grounded");continue
                authors=" ".join(v for vals in self.packet[key]["authors"].values() for v in vals)
                if not sane(case["origin"],160) or (org_key(case["origin"])!=org_key(doc["publisher"]) and norm(case["origin"]) not in norm(texts+" "+authors)):
                    reject("case_origin_not_grounded");continue
                if kind=="primary_research" and org_key(case["origin"])==org_key(doc["publisher"]):
                    # A journal is a venue, not automatically the investigators.
                    reject("research_origin_is_publisher");continue
                if not ACTION.search(passes["detail"].text) or not (ORIGIN.search(passes["origin"].text) or ACTION.search(passes["origin"].text)):
                    reject("case_action_or_origin_not_grounded");continue
                if not CASE.search(passes["case"].text+" "+doc["title"]):
                    reject("case_specificity_not_grounded");continue
            if "methods" in passes and (passes["methods"].id==passes["results"].id or not METHOD.search(passes["methods"].text) or not RESULT.search(passes["results"].text)):
                reject("original_methods_results_not_grounded");continue
            proof={"version":1,"old_kind":old,"kind":kind,"case":case,"anchors":{k:anchor_record(p) for k,p in passes.items()}}
            if not proof_valid(proof,kind,case,doc["document_text"]):
                reject("invalid_case_proof");continue
            upgraded={**doc,"kind":kind,"case_evidence":case,"case_review_proof":proof}
            # Preserve the general source eligibility anchor, identity, title and scope.
            changes.append(upgraded)
            reasons["case_upgraded_"+case["role"]]+=1
            self.last_diagnostics.setdefault(key,[]).append("case_upgraded_"+case["role"])
            if kind!=old:reasons["kind_corrected"]+=1
        return changes,dict(reasons)
