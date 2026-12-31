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
from .document_identity import org_key, valid_record, verify_publisher_proof
from .passage_index import PassageIndex, ReviewResponseError
from .source_documents import GAP, MAX_TEXT, SOURCE_KINDS
from .source_search_policy import case_lead_title
from .official_sources import identity_for_url
from .source_qualification import norm, sane
from .case_specificity import (SCOPE,TIME_BASIS,STATUS,LITERALS,PERIOD,RECORD,EXECUTED,OBSERVED,
    generic_name,official_alias_matches,concrete_evidence,valid_specificity,bind_case_identity,original_fact_span,PASSAGE_FACT_FIELDS,actual_record_span,RECORD_ACTION,RECORD_RELATION,RECORD_PERIOD_LABEL)

MAX_REVIEW_REQUESTS=2
MAX_REVIEW_DOCUMENTS=6
MAX_PER_REQUEST=3
MAX_REVIEW_CHARS=12000
PER_DOCUMENT_CHARS=2000
RESEARCH_DOCUMENT_CHARS=3200
HEX=re.compile(r"^[0-9a-f]{64}$")
CASE=re.compile(r"\b(?:case study|project|restoration|field study|trial|program|experiment|survey|monitoring|investigation|implementation|exhibition|ruling|archive)\b|사업|사례|복원|연구|실증|현장|관측|판결|조사|프로젝트|事例|調査|实验|恢复",re.I)
ACTION=re.compile(r"\b(?:completed|conducted|implemented|restored|began|established|observed|measured|collected|undertook|evaluated|surveyed|installed|carried out|held|published)\b|완료|실시|진행|수행|복원|관찰|측정|설치|개최|확인|조사|판결|実施|観察|进行|开展",re.I)
ORIGIN=re.compile(r"\b(?:we|our team|our study|the authors|partnership|partner|researchers|scientists|agency|district|service|department|commission|institute|joint|managed|conducted|collected|implemented)\b|본 연구|우리 연구|연구진|조사단|공동|주관|수행기관|실시|추진|직접|운영|관리|調査|研究者|本研究",re.I)
METHOD=re.compile(r"\b(?:methods?|methodology|sampling|sampled|transects?|quadrats?|measured|measurements?|collected|field campaign|experiment|surveyed|observations?|protocol)\b|연구방법|연구 방법|조사 방법|측정|채집|표본|실험|관측|현장 조사|분석 방법|方法|測定|调查方法",re.I)
RESULT=re.compile(r"\b(?:results?|findings?|found|observed|recorded|detected|increased|decreased|measured|completed|restored|confirmed|revealed)\b|연구 결과|조사 결과|분석 결과|결과|확인|증가|감소|관찰|발견|복원|完了|結果|发现",re.I)
YEAR=re.compile(r"\b(?:18|19|20)\d{2}\b|\d{1,2}월|\d{4}년")
REASONS={"case_confirmed","primary_study_confirmed","no_actual_case","insufficient_case","unrelated_case","not_original"}
ANCHORS={"case_id":"case","origin_id":"origin","detail_id":"detail","methods_id":"methods","results_id":"results",
         "actor_id":"actor","target_id":"target","period_id":"period","action_id":"action"}
SPEC_FIELDS={"scope","time_basis","action_status",*LITERALS}
CASE_IDS={"case_id","origin_id","detail_id","actor_id","target_id","period_id","action_id"}
DESCRIPTIVE_IDS=CASE_IDS-{"detail_id"}
FIELDS={"kind","role","name","origin","reason",*SPEC_FIELDS,*ANCHORS}
METHOD_SECTION=re.compile(r"\b(?:materials and methods|sampling methodology|study design|field methods|data collection|methodology|methods)\b|연구\s*방법|재료\s*및\s*방법|조사\s*방법|調査方法",re.I)
METHOD_EXEC=re.compile(r"\b(?:we (?:conducted|combined|resurveyed|established|collected|observed|recorded|used|applied|measured)|our study was conducted|field campaign|study reaches|sampling methodology|surveyors followed|transects|quadrats)\b|본 연구.{0,65}(?:조사|측정|분석)|조사하였다|측정하였다|실험하였다",re.I)
RESULT_EXEC=re.compile(r"\b(?:our research results indicate|results indicate|results documented|we found|we observed|were recorded|were observed|were detected|results showed|observed differences|study revealed|in total|increased significantly|improved markedly)\b|(?:연구|조사|분석) 결과.{0,80}(?:확인|증가|감소|나타났)|관찰되었다|확인되었다",re.I)
RESULT_SECTION=re.compile(r"\b(?:results and discussion|study results|findings|results)\b|연구\s*결과|조사\s*결과|分析結果",re.I)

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
    hint=str(doc.get("case_hint",""))[:150]
    t=bool((case_lead_title(title) or CASE.search(title)) and not generic_name(title))
    # Exact name hints or original title/body cues route actual records early.
    # None of these heuristics qualifies a document by itself.
    record=bool(RECORD_ACTION.search(body) and RECORD_RELATION.search(body))
    strong=bool((CASE.search(body) and EXECUTED.search(body)) or record)
    actual_time=bool(PERIOD.search(body) or RECORD.search(body))
    methods=bool(METHOD.search(body) and RESULT.search(body) and ORIGIN.search(body))
    named_hint=bool(hint and not generic_name(hint) and norm(hint) in norm(body))
    if not (strong and actual_time and (t or methods or named_hint or record)):return 0
    # Specific case and actuality/time outrank general program vocabulary.
    return 5*int(t)+8*int(named_hint)+4*int(record)+3*int(methods)+2*int(bool(METHOD_SECTION.search(body)))+2*int(bool(RESULT_SECTION.search(body)))+int(doc.get("kind") in PRIMARY)

def pick_documents(documents,budget):
    if budget["remaining_requests"]<1 or budget["remaining_documents"]<1 or budget["remaining_chars"]<240:
        return []
    candidates=[d for d in documents if core_ready(d) and d.get("case_evidence",{}).get("role","context")=="context"
                and source_key(d) not in budget["seen"] and rank_score(d)>0]
    ranked=sorted(candidates,key=rank_score,reverse=True)
    limit=min(MAX_PER_REQUEST,budget["remaining_documents"],budget["remaining_chars"]//PER_DOCUMENT_CHARS or 1)
    return ranked[:limit]

def candidate_diagnostics(documents,budget,chosen):
    """One controlled decision per eligible original, incl. documents never shown to AI."""
    from urllib.parse import urlsplit
    from .cache_url import attempt_key
    selected={source_key(d) for d in chosen}
    rows=[]
    for d in documents:
        key=source_key(d);score=rank_score(d) if core_ready(d) else 0
        reason=("selected" if key in selected else "already_case_qualified" if d.get("case_evidence",{}).get("role") in {"firsthand","secondary"}
                else "already_reviewed" if key in budget["seen"] else "core_not_ready" if not core_ready(d)
                else "no_candidate_signals" if not score else "budget_or_priority_deferred")
        rows.append({"host":urlsplit(d.get("url","")).hostname,"url_id":hashlib.sha256(attempt_key(d.get("url","" )).encode()).hexdigest()[:16],"rank_score":score,"decision":reason})
    return rows

# The model sees short request-local aliases. The decoder resolves them to the
# immutable original passage IDs; stored proof still uses offsets and hashes.
CONTEXT_SCOPES=sorted(SCOPE-{"specific_actual"})
CONTEXT_REASONS=sorted(REASONS-{"case_confirmed","primary_study_confirmed"})
MODEL_CASE_FIELDS={"name","origin","time_basis","action_status",*(set(LITERALS)-PASSAGE_FACT_FIELDS),*CASE_IDS}

# Source type is independently qualified before case review. Only narrow,
# evidence-backed type corrections are offered, not a fresh arbitrary choice.
STUDY_KINDS={"primary_research","scholarly_review"}
FIRSTHAND_TRANSITIONS={"editorial_report":"firsthand_reporting","documentary_transcript":"primary_media"}
AUTHOR_FIELDS=("citation_author","author","dc.creator","pdf_author")
MAX_AUTHOR_IDENTITIES=6

def verified_identity_options(doc):
    """Names taken from this fresh original, not search results or AI text.
    Metadata is a candidate identity only: body proof is still mandatory."""
    proof=doc.get("publisher_identity")
    publisher=doc.get("publisher","")
    publisher_ok=verify_publisher_proof(doc,proof,publisher)
    old=doc.get("kind")
    scholarly=publisher_ok and (old in STUDY_KINDS or (old in SECONDARY and proof["role"]=="journal"))
    direct_kind=(old if old in PRIMARY-{"primary_research"} else FIRSTHAND_TRANSITIONS.get(old,"")) if not scholarly else ""
    # An issuer's own documented artifact/building/operation can originate in
    # an eligible reference/explainer rather than a report. The descriptive
    # role still needs verified publisher, actual responsibility and action.
    if not scholarly and not direct_kind and publisher_ok and proof["role"] in {"publisher","operator","site_label"} and old in {"authoritative_reference","professional_explainer","reference_work"}:
        direct_kind="primary_document"
    candidates=[];seen=set()
    # A journal/venue is not its article's investigators.
    if direct_kind and publisher_ok and proof["role"]!="journal" and sane(publisher,160):
        candidates.append({"name":publisher,"type":"publisher"})
        seen.add(org_key(publisher))
    if scholarly or direct_kind in {"firsthand_reporting","primary_media","primary_document"}:
        meta=doc.get("document_metadata",{})
        # Prefer the explicit article author field over weaker generic page/
        # PDF bylines; do not merge alternate metadata spellings into a new
        # author roster. Keep the original literal spelling for proof.
        for k in ("citation_author","dc.creator","author","pdf_author"):
            vals=meta.get(k,[])
            if not isinstance(vals,list):continue
            authors=[];author_keys=set()
            for v in vals:
                if len(authors)>=MAX_AUTHOR_IDENTITIES:break
                if not isinstance(v,str) or not sane(v,160) or generic_name(v) or not org_key(v) or org_key(v) in seen:continue
                if re.search(r"@|https?://|[\r\n\x00]",v):continue
                if org_key(v)==org_key(publisher):continue
                # Reversed author-name ordering is an alternate spelling,
                # not a second researcher. Do not substitute names.
                name_key=tuple(sorted(norm(v).split()))
                if not name_key or name_key in author_keys:continue
                author_keys.add(name_key);authors.append({"name":v,"type":"author"})
            if authors:
                candidates.extend(authors);break
    return direct_kind,scholarly,candidates

def _enum(values):
    return {"type":"string","enum":list(values)}

def _object(properties):
    return {"type":"object","additionalProperties":False,"properties":properties,"required":list(properties)}

def schema(packet):
    """Each source has its own closed choices and conditional evidence shape.

    Nested anyOf branches are supported by Structured Outputs. All branch
    properties are required; context never has a case name or case IDs.
    A firsthand research branch requires both method and result anchors.
    """
    defs={};sources={}
    for key,doc in packet.items():
        aliases=[pid for pid,_ in doc["passages"]]
        if not aliases:raise ValueError("empty case review packet")
        defs[key+"_ids"]=_enum(aliases)
        ids={"$ref":"#/$defs/"+key+"_ids"}
        groups=doc["passage_groups"]
        # Only restrict groups when the existing underlying verifier already
        # requires that signal. Actor and target may use any shown passage.
        def group_ref(name,labels):
            allowed={pid for label in labels for pid in groups.get(label,[])}
            values=[pid for pid in aliases if pid in allowed]
            if not values:return None
            defs[key+"_"+name]=_enum(values)
            return {"$ref":"#/$defs/"+key+"_"+name}
        action=group_ref("action",["executed_fact"])
        record_action=group_ref("record_action",["record_action_fact"])
        record_time=group_ref("record_time",["record_time_fact"])
        outcome=group_ref("outcome",["observed_fact"])
        time=group_ref("time",["time_fact"])
        origin=group_ref("origin",["origin","executed"])
        method=group_ref("methods",["methods"])
        result=group_ref("results",["results"])
        old=doc["prior_kind"]
        options=doc["identity_candidates"]
        direct_kind=doc["firsthand_kind"]
        scholarly=doc["research_allowed"]
        authors=[x["id"] for x in options if x["type"]=="author"]
        direct_ids=[x["id"] for x in options] if direct_kind else []
        context={"scope":_enum(CONTEXT_SCOPES)}
        variants=[_object({"decision":_enum(["context"]),**context,"reason":_enum(CONTEXT_REASONS)})]
        research={"methods_id":method,"results_id":result}
        if scholarly and authors and method and result and old!="primary_research":
            variants.append(_object({"decision":_enum(["research_context"]),**context,**research}))
        if record_action and origin and record_time:
            s={"type":"string"}
            descriptive={"name":s,"time_basis":_enum(sorted(TIME_BASIS)),"action_status":_enum(sorted(STATUS)),"target":s,
                "case_id":ids,"origin_id":origin,"actor_id":ids,"target_id":ids,"period_id":record_time,"action_id":record_action}
            record_actor=group_ref("record_actor",["record_identity_actor"])
            if direct_ids and record_actor:
                variants.append(_object({"decision":_enum(["firsthand_record"]),"evidence":_object({**descriptive,"actor_id":record_actor,"identity_id":_enum(direct_ids)})}))
            if old in SECONDARY:
                variants.append(_object({"decision":_enum(["secondary_record"]),"evidence":_object({**descriptive,"actor":s,"origin":s})}))
        if action and outcome and origin and time:
            s={"type":"string"}
            common={"name":s,"time_basis":_enum(sorted(TIME_BASIS)),"action_status":_enum(sorted(STATUS)),
                    "target":s,
                    "case_id":ids,"origin_id":origin,"actor_id":ids,"target_id":ids,"period_id":time,
                    "action_id":action,"detail_id":outcome}
            actor_ref=group_ref("identity_actor",["identity_actor"])
            study_origin=group_ref("research_origin",["research_origin"])
            if direct_ids and actor_ref:
                direct={**common,"actor_id":actor_ref,"identity_id":_enum(direct_ids)}
                variants.append(_object({"decision":_enum(["firsthand"]),"evidence":_object(direct)}))
            if scholarly and authors and actor_ref and study_origin and method and result:
                study={**common,"actor_id":actor_ref,"origin_id":study_origin,"identity_id":_enum(authors)}
                variants.append(_object({"decision":_enum(["research_firsthand"]),"evidence":_object(study),**research}))
            if old in SECONDARY:
                # Secondary accounts need an actual named attribution and a
                # literal actor. They do not borrow the publisher's identity.
                variants.append(_object({"decision":_enum(["secondary"]),"evidence":_object({**common,"actor":s,"origin":s})}))
        sources[key]={"anyOf":variants}
    return {**_object({"sources":_object(sources)}),"$defs":defs}

def _matches_model_schema(value,shape,defs):
    """Local validation of the deliberately small schema subset, fail closed."""
    if "$ref" in shape:
        ref=shape["$ref"]
        return ref.startswith("#/$defs/") and ref[8:] in defs and _matches_model_schema(value,defs[ref[8:]],defs)
    if "anyOf" in shape:
        return any(_matches_model_schema(value,v,defs) for v in shape["anyOf"])
    if shape.get("type")=="string":
        return isinstance(value,str) and ("enum" not in shape or value in shape["enum"])
    if shape.get("type")=="object":
        props=shape["properties"]
        return isinstance(value,dict) and set(value)==set(props) and all(_matches_model_schema(value[k],v,defs) for k,v in props.items())
    return False


def anchor_record(p):
    return {"start":p.start,"end":p.end,"sha256":p.sha256}

def proof_valid(proof,kind,case,text=None,*,allow_deselected=False,require_specific=False,publisher_identity=None,metadata=None):
    if proof=={}:return not (require_specific and case.get("role","context")!="context")
    if not isinstance(proof,dict) or type(proof.get("version")) is not int or proof["version"] not in {1,2,3}:return False
    version=proof["version"]
    if set(proof)!={"version","old_kind","kind","case","anchors"}|({"specificity"} if version>=2 else set())|({"profile"} if version==3 else set()):return False
    if require_specific and version<2:return False
    if version==3 and proof.get("profile")!="actual_record":return False
    if (proof["kind"]!=kind or proof["old_kind"] not in SOURCE_KINDS or not valid_case(proof["case"],kind)
            or (proof["case"]!=case and not (allow_deselected and case==empty_case()))):
        return False
    role=proof["case"]["role"];anchors=proof["anchors"]
    if not isinstance(anchors,dict) or not set(anchors)<=set(ANCHORS.values()):return False
    if version==3 and (role=="context" or kind=="primary_research"):return False
    required=({ANCHORS[k] for k in (DESCRIPTIVE_IDS if version==3 else CASE_IDS)} if version>=2 else {"case","origin","detail"}) if role!="context" else set()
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
    if version>=2:
        if role!="context" and not valid_specificity(proof["specificity"],anchors,text,publisher_identity,metadata,descriptive=version==3):return False
        if role=="context" and proof["specificity"]!={}:return False
    return True

def defer_initial_case(doc):
    """Initial suitability analysis may suggest a case, never certify its specificity."""
    if doc.get("case_evidence",{}).get("role","context")=="context":return doc
    name=doc["case_evidence"].get("name","")
    out={**doc,"case_evidence":empty_case()}
    if sane(name,150) and not generic_name(name):out["case_hint"]=name
    if all(k in doc for k in ("core_anchor_sha256","core_anchor_start","core_anchor_end")):
        out.update(anchor_sha256=doc["core_anchor_sha256"],qualification_anchor_start=doc["core_anchor_start"],qualification_anchor_end=doc["core_anchor_end"])
    return out

class CaseReviewPacket:
    def __init__(self,documents,topic,char_limit=MAX_REVIEW_CHARS):
        self.index=PassageIndex(documents)
        self.packet={};self.shown=set();self.chars=0
        for key,doc in self.index.documents.items():
            title=doc["title"]
            words={w for w in norm(title+" "+str(doc.get("case_hint",""))).split() if len(w)>=4 and w not in {"project","restoration","study","wetland","wetlands","research","report","initial","responses","functions"}}
            passages=self.index.by_source[key]
            def relevance(p):
                t=norm(p.text);return min(4,sum(w in t for w in words))
            def order(regex):
                return sorted((p for p in passages if regex.search(p.text)),key=lambda p:(-relevance(p),-int(bool(CASE.search(p.text))),-int(bool(ACTION.search(p.text))),p.start))
            # Build separate evidence buckets from actual extracted original headings/cues,
            # not model-written evidence or navigation. Priority on original method/results.
            study=doc["kind"] in {"primary_research","scholarly_review"}
            period_linked=sorted((p for p in passages if PERIOD.search(p.text) and (CASE.search(p.text) or relevance(p)>0)),
                key=lambda p:(-relevance(p),-int(bool(EXECUTED.search(p.text))),p.start))
            groups=[order(CASE),order(ORIGIN),period_linked+order(PERIOD),order(EXECUTED),order(OBSERVED)]
            if not study:
                # Rank original event-time/action clauses independently of
                # generic CASE/ORIGIN keywords or page-level year counts.
                actual_periods=sorted((p for p in passages if actual_record_span(p.text,"period") or actual_record_span(p.text,"period","record_identifier")),key=lambda p:(-int(bool(RECORD_PERIOD_LABEL.search(p.text))),-relevance(p),p.start))
                actual_actions=sorted((p for p in passages if actual_record_span(p.text,"action")),key=lambda p:(-relevance(p),p.start))
                groups=[actual_periods,actual_actions,order(RECORD_RELATION)]+groups
            if study:
                def source_action_order(regex):
                    return sorted((p for p in passages if regex.search(p.text)),key=lambda p:(-int(bool(re.search(r"\b(?:we|our|this study|were recorded|were observed)\b|본 연구|조사하였다|확인되었다",p.text,re.I))),-relevance(p),p.start))
                groups=[source_action_order(METHOD_EXEC),source_action_order(RESULT_EXEC),order(METHOD_SECTION),order(RESULT_SECTION),order(METHOD),order(RESULT)]+groups
            else:groups += [order(METHOD),order(RESULT)]
            chosen=[];size=0;cap=min(RESEARCH_DOCUMENT_CHARS if study else PER_DOCUMENT_CHARS,max(0,char_limit-self.chars))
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
              "passages":[[p.id,p.text] for p in sorted(chosen,key=lambda x:x.start)],
              "passage_groups":{label:[p.id for p in chosen if regex.search(p.text)]
                  for label,regex in (("case",CASE),("origin",ORIGIN),("period",PERIOD),("executed",EXECUTED),("observed",OBSERVED),
                                      ("methods",METHOD),("results",RESULT),("method_section",METHOD_SECTION),("result_section",RESULT_SECTION))}}
    def model_view(self):
        """A short-ID view, not a new evidence source. Alias IDs are unique
        across the entire request and never accepted by another source."""
        packet={};lookup={};serial=0;identity_serial=0
        for key,doc in self.packet.items():
            mapping={}
            for pid,_ in doc["passages"]:
                serial+=1
                mapping[pid]=f"p{serial}"
            lookup[key]={short:pid for pid,short in mapping.items()}
            firsthand_kind,scholarly,options=verified_identity_options(self.index.documents[key])
            identities=[]
            for option in options:
                identity_serial+=1
                identities.append({"id":f"a{identity_serial}",**option})
            # Preserve the exact shown passage and select only actor passages
            # with actual named identity or action cues. Research origin links
            # additionally need author names or the study's own action voice.
            original=self.index.documents[key]
            registration=identity_for_url(original.get("document_url") or original.get("url",""))
            aliases=[]
            publisher=next((x for x in identities if x["type"]=="publisher"),None)
            if publisher and registration and org_key(publisher["name"]) in {org_key(a) for a in (registration[0],*registration[1])}:
                aliases=[a for a in (registration[0],*registration[1]) if len(a)>=3]
                # Show only source-visible aliases; canonical name remains the code-owned choice.
                visible=list(dict.fromkeys(a for a in aliases if any(re.search(r"(?<!\w)"+re.escape(a)+r"(?!\w)",t,re.I) for _,t in doc["passages"])))
                if visible:publisher["aliases"]=visible[:3]
            names=[x["name"] for x in identities]+aliases
            names=[" "+norm(name)+" " for name in names if norm(name)]
            named=lambda t:any(n in (" "+norm(t)+" ") for n in names)
            first_person=re.compile(r"\b(?:we|our|this study|the authors)\b|본 연구|우리 연구|研究者|本研究",re.I)
            groups={group:[mapping[pid] for pid in ids] for group,ids in doc["passage_groups"].items()}
            groups["executed_fact"]=[mapping[pid] for pid,t in doc["passages"] if original_fact_span(t,"action")]
            groups["record_action_fact"]=[mapping[pid] for pid,t in doc["passages"] if actual_record_span(t,"action")]
            groups["record_time_fact"]=[mapping[pid] for pid,t in doc["passages"] if actual_record_span(t,"period") or actual_record_span(t,"period","record_identifier")]
            groups["record_identity_actor"]=[mapping[pid] for pid,t in doc["passages"] if named(t) or (RECORD_RELATION.search(t) and actual_record_span(t,"action"))]
            groups["origin"]=list(dict.fromkeys(groups["origin"]+[mapping[pid] for pid,t in doc["passages"] if RECORD_RELATION.search(t)]))
            groups["observed_fact"]=[mapping[pid] for pid,t in doc["passages"] if original_fact_span(t,"outcome")]
            groups["time_fact"]=[mapping[pid] for pid,t in doc["passages"] if original_fact_span(t,"period") or original_fact_span(t,"period","record_identifier")]
            groups["identity_actor"]=[mapping[pid] for pid,t in doc["passages"] if named(t) or EXECUTED.search(t)]
            groups["research_origin"]=[mapping[pid] for pid,t in doc["passages"] if (named(t) or first_person.search(t)) and (ORIGIN.search(t) or EXECUTED.search(t))]
            packet[key]={k:v for k,v in doc.items() if k not in {"authors","passages","passage_groups"}}
            packet[key].update(passages=[[mapping[pid],text] for pid,text in doc["passages"]],
                               passage_groups=groups,identity_candidates=identities,
                               firsthand_kind=firsthand_kind,research_allowed=scholarly)
        return packet,lookup

    def evaluate_model(self,verdict):
        """Decode only legal selections. Never repair or guess a missing ID.
        Invalid rows remain rejected independently; valid siblings still face
        the full original semantic and cryptographic proof verifier."""
        packet,lookup=self.model_view()
        contract=schema(packet)
        rows=verdict.get("sources",{}) if isinstance(verdict,dict) else {}
        if not isinstance(rows,dict) or set(rows)!=set(packet):
            self.last_diagnostics={}
            return [],{"invalid_case_response_coverage":1}
        canonical={};bad=[]
        for key,raw in rows.items():
            shape=contract["properties"]["sources"]["properties"][key]
            if not _matches_model_schema(raw,shape,contract["$defs"]):
                canonical[key]=None;bad.append(key);continue
            decision=raw["decision"]
            old=packet[key]["prior_kind"]
            row={k:"" for k in FIELDS}
            row["kind"]=old
            row["role"]="context"
            if decision in {"context","research_context"}:
                row["scope"]=raw["scope"]
                row["reason"]=raw.get("reason","primary_study_confirmed")
            else:
                evidence=dict(raw["evidence"])
                if decision not in {"secondary","secondary_record"}:
                    selected=evidence.pop("identity_id")
                    identity=next(x for x in packet[key]["identity_candidates"] if x["id"]==selected)
                    # Canonical identity is retrieved from the original, never
                    # copied from model-written names. Existing actor/role
                    # proof checks still bind this identity to actual action.
                    evidence.update(actor=identity["name"],origin=identity["name"])
                row.update(evidence)
                row.update(role="secondary" if decision in {"secondary","secondary_record"} else "firsthand",
                           scope="specific_actual",reason="case_confirmed")
                if decision in {"firsthand","firsthand_record"}:row["kind"]=packet[key]["firsthand_kind"]
            if decision in {"research_context","research_firsthand"}:
                row["kind"]="primary_research"
                row.update(methods_id=raw["methods_id"],results_id=raw["results_id"])
            for k in ANCHORS:
                if row[k]:row[k]=lookup[key][row[k]]
            if row["role"]!="context":
                for field,anchor_field in (("period","period_id"),("action","action_id"),("outcome","detail_id")):
                    if not row[anchor_field]:continue
                    p=self.index.resolve(key,row[anchor_field],field="case_reassessment",allowed_ids=self.shown)
                    selector=actual_record_span if decision in {"firsthand_record","secondary_record"} else original_fact_span
                    row[field]=selector(p.text,field,row["time_basis"])
            canonical[key]=row
        changes,reasons=self.evaluate({"sources":canonical})
        if bad:
            reasons["invalid_case_row"]-=len(bad)
            if not reasons["invalid_case_row"]:del reasons["invalid_case_row"]
            reasons["invalid_case_model_contract"]=len(bad)
            for key in bad:self.last_diagnostics[key]=["invalid_case_model_contract"]
        return changes,reasons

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
                if any(row[k] for k in ANCHORS) or any(row[k] for k in SPEC_FIELDS-{"scope"}) or row["scope"]=="specific_actual" or row["reason"] in {"case_confirmed","primary_study_confirmed"}:reject("inconsistent_context")
                else:reject(row["reason"])
                continue
            if case["role"]!="context" and row["reason"]!="case_confirmed":
                reject("case_reason_inconsistent");continue
            if case["role"]=="context" and (kind!="primary_research" or row["reason"]!="primary_study_confirmed"):
                reject("unsupported_kind_change");continue
            if kind!=old:
                allowed_kind,scholarly,_=verified_identity_options(doc)
                if (kind=="primary_research" and not scholarly) or (kind!="primary_research" and (case["role"]!="firsthand" or kind!=allowed_kind)):
                    reject("unsupported_kind_change");continue
            descriptive=case["role"]!="context" and not row["detail_id"] and not row["outcome"]
            if descriptive and kind=="primary_research":reject("research_requires_methods_and_results");continue
            needed=set(DESCRIPTIVE_IDS if descriptive else CASE_IDS) if case["role"]!="context" else set()
            if kind=="primary_research" and (old!=kind or case["role"]=="firsthand"):
                needed|={"methods_id","results_id"}
            if {k for k in ANCHORS if row[k]}!=needed:
                reject("missing_or_extra_case_anchors");continue
            try:passes={ANCHORS[k]:self.index.resolve(key,row[k],field="case_reassessment",allowed_ids=self.shown) for k in needed}
            except ReviewResponseError as exc:reject(exc.code);continue
            if (case["role"]=="firsthand" or kind!=old) and any(valid_record(x) and x["role"]=="article_origin" and org_key(x["name"])!=org_key(doc["publisher"]) for x in doc.get("source_origins",[])):
                reject("reposted_original");continue
            repaired_identity=False
            if case["role"]!="context":
                row,repaired_identity,why=bind_case_identity(row,passes,doc)
                if why:reject(why);continue
                case["name"]=row["name"]
                texts=" ".join(p.text for p in passes.values())
                authors=" ".join(v for vals in self.packet[key]["authors"].values() for v in vals)
                if not sane(case["origin"],160) or (not official_alias_matches(doc,case["origin"]) and norm(case["origin"]) not in norm(texts+" "+authors)):
                    reject("case_origin_not_grounded");continue
                if case["role"]=="secondary" and (" "+norm(case["origin"])+" ") not in (" "+norm(passes["origin"].text)+" "):
                    reject("secondary_origin_not_in_attribution_passage");continue
                if kind=="primary_research" and official_alias_matches(doc,case["origin"]):
                    # A journal is a venue, not automatically the investigators.
                    reject("research_origin_is_publisher");continue
                # Execution and observed result are different facts. A study's
                # measured increase/result need not repeat an execution verb.
                if not (actual_record_span(passes["action"].text,"action") if descriptive else EXECUTED.search(passes["action"].text)):
                    reject("case_action_not_grounded");continue
                if not descriptive and not OBSERVED.search(passes["detail"].text):
                    reject("case_outcome_not_grounded");continue
                if not (ORIGIN.search(passes["origin"].text) or EXECUTED.search(passes["origin"].text) or (descriptive and RECORD_RELATION.search(passes["origin"].text))):
                    reject("case_responsibility_not_grounded");continue
                if not CASE.search(passes["case"].text+" "+doc["title"]) and not (descriptive and (RECORD_ACTION.search(passes["action"].text) or RECORD_RELATION.search(passes["origin"].text))):
                    reject("case_specificity_not_grounded");continue
            specificity={}
            if case["role"]!="context":
                specificity,why=concrete_evidence(row,passes,doc,descriptive=descriptive)
                if why:reject(why);continue
            elif row["scope"]=="specific_actual" or any(row[k] for k in SPEC_FIELDS-{"scope"}):
                reject("inconsistent_context");continue
            if "methods" in passes:
                if passes["methods"].id==passes["results"].id:
                    reject("methods_results_same_anchor");continue
                if not METHOD.search(passes["methods"].text):
                    reject("methods_evidence_cue_missing");continue
                if not RESULT.search(passes["results"].text):
                    reject("results_evidence_cue_missing");continue
            proof={"version":3 if descriptive else 2,"old_kind":old,"kind":kind,"case":case,"anchors":{k:anchor_record(p) for k,p in passes.items()},"specificity":specificity,**({"profile":"actual_record"} if descriptive else {})}
            if not proof_valid(proof,kind,case,doc["document_text"],require_specific=True,publisher_identity=doc.get("publisher_identity"),metadata=doc.get("document_metadata",{})):
                reject("invalid_case_proof");continue
            upgraded={**doc,"kind":kind,"case_evidence":case,"case_review_proof":proof}
            # Preserve the general source eligibility anchor, identity, title and scope.
            changes.append(upgraded)
            reasons["case_upgraded_"+case["role"]]+=1
            self.last_diagnostics.setdefault(key,[]).append("case_upgraded_"+case["role"])
            if repaired_identity:
                reasons["case_identity_label_normalized"]+=1
                self.last_diagnostics[key].append("case_identity_label_normalized")
            if kind!=old:reasons["kind_corrected"]+=1
        return changes,dict(reasons)
