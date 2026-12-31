"""Pre-writing original-fact routing cards. No model-authored facts are accepted
as evidence: fields point only to immutable, actually presented original slices.

Cards suggest what to read (subject, time, method, outcome, limitation and status).
They are not semantic verdicts and never relax the independent claim audit.
"""
from __future__ import annotations

import json
import re
import unicodedata
from copy import deepcopy
from .passage_index import ReviewResponseError, strict_object

FACETS=("subject_scope","period","method","observed_outcome","limitation",
        "general_context","current_status")
CARD_INSTRUCTIONS=(
    "For source_fact_cards, select ONE actual original passage alias from each source for each available facet: "
    "subject_scope (exact population/place/system or definition), period (study, event, observation or publication date; distinguish them), "
    "method (what was measured and how), observed_outcome (actual observed result with comparison and unit), "
    "limitation (explicit caveat, what was not evaluated), general_context (explanatory principle), "
    "current_status (explicit as-of status, completed vs monitoring ongoing). "
    "Also return named_subject_original and named_subject_ko only for a specific named project, place, person or event that the title and subject_scope passage explicitly identify. Copy the original name exactly, and provide its Korean spelling if confident. Otherwise use null for both. Do not supply generic topic words. "
    "Use null when a facet is absent from the supplied passages. Never guess, invent, infer a general result from a local study, "
    "or treat a goal as an outcome. These fields are navigation to exact original material, not factual approval."
)
WRITER_SCOPE_POLICY=(
    "For each original fact card, read the actual passage behind the alias. A facet label is only a navigation hint, not evidence. "
    "If a facet is null, the missing detail is not established by the card; only other explicitly supporting original passages may fill it. "
    "Preserve the measured object, location, population, period, comparator, units, method, uncertainty and limitations together. "
    "Do not turn a regional history, role description, or project objective into a global outcome, an effect measured by that project, "
    "or a general statement about all systems. Conference abstracts can support what they actually report, not unreported methods or results. "
    "For current state distinguish dates of publication, construction, measurement and monitoring; include verified as-of dates when relevant. "
    "Do not imply an ongoing construction project from ongoing monitoring. For real cases separate actions, observed results and expected outcomes. "
    "Cite the source that actually supports the named entity, not another source about a similar subject. "
    "When a numerical example is a secondary quotation, preserve attribution, time, population, conditions and what the number actually measures. "
    "Never put a site-specific general capacity or baseline into a before/after restoration table as a measured change. Define target states separately from methods to achieve them. "
    "Do not attach a source merely because it is selected. Keep each source's exact identifier in the section's source_keys and paragraph aliases. "
    "If evidence is missing, omit the optional claim or explicitly state the limitation; never add filler or invented quantitative details."
)
REVIEW_SCOPE_POLICY=(
    "Verify the measured object and scope in addition to literal numbers. The same number associated with a different entity, "
    "unit, population, period or comparison is NOT support. A related project or regional example cannot establish a universal conclusion. "
    "Distinguish a project objective or estimated benefit from a measured outcome, construction completion from subsequent monitoring, "
    "and a publication date from an observation date. For named cases, require an allowed source directly about that case. "
    "If another selected original is the real source, reject wrong_source rather than accepting the wrong citation. "
    "Check every table cell against its row and column headers: a numeric example can be valid by itself yet misleading under a different metric or before/after heading. "
    "Reject generalized capacities presented as measured changes, unmeasured functions presented as results, a target presented as a technique, and contemporary trends inferred solely from old local research. "
    "Do not require invented detail or treat a conference abstract's unstated information as proven."
)


NAME_FIELDS=("named_subject_original","named_subject_ko")

def norm_name(text):
    return " ".join(re.findall(r"[^\W_]+",unicodedata.normalize("NFKC",str(text)).casefold()))

def card_schema(choices,keys):
    names={name:{"anyOf":[{"type":"string"},{"type":"null"}]} for name in NAME_FIELDS}
    return strict_object({key:strict_object({**{name:{"anyOf":[choices.options({key}),{"type":"null"}]} for name in FACETS},**names})
                          for key in keys})

# Exact name candidates from publisher titles, independently confirmed in the
# retrieved original. No hard-coded inventory of named projects.
GEO_SUFFIXES={
    "National Wildlife Refuge":("국립야생동물 보호구역","국립 야생동물 보호구역","보호구역"),
    "River":("강","하천"),"Creek":("크릭","하천","강"),"Lake":("호수","호"),
    "Basin":("분지","유역"),"National Park":("국립공원",),"Preserve":("보호구역",),
    "Estuary":("하구",),"Marsh":("습지",),"Wetland":("습지",),
}
TITLE_NAME=re.compile(r"\b(?:[A-Z][A-Za-z'’-]+\s+){1,4}(?:"+ "|".join(re.escape(x) for x in sorted(GEO_SUFFIXES,key=len,reverse=True))+r")\b")

def title_name_candidates(doc):
    title=str(doc.get("title",""))
    result=[]
    for m in TITLE_NAME.finditer(title):
        candidate=m.group().strip()
        # Leading title-case genre terms are not part of the entity.
        candidate=re.sub(r"^(?:Restoration|Study|Research|Project|The)\s+","",candidate)
        if len(candidate)>=6:result.append(candidate)
    return result


def name_variants(original,ko=""):
    from .korean_terms import known_name_aliases
    result={norm_name(original),*(norm_name(x) for x in known_name_aliases(original))}
    if isinstance(ko,str) and ko.strip():result.add(norm_name(ko))
    for suffix,translations in GEO_SUFFIXES.items():
        if original.casefold().endswith(" "+suffix.casefold()):
            prefix=original[:-(len(suffix)+1)].strip()
            if prefix:
                result.update(norm_name(prefix+" "+t) for t in translations)
                if len(prefix.split())>=2:result.add(norm_name(prefix))
    return sorted(v for v in result if len(v)>=4)


def grounded_name(row,key,facets,index):
    """Original title literal and ANY exact supporting original passage, not
    dependent on the optional AI-selected subject facet or Korean gloss."""
    doc=index.documents[key]
    title=norm_name(doc["title"])
    original=row.get("named_subject_original");ko=row.get("named_subject_ko")
    if not isinstance(ko,str) or not re.search(r"[가-힣]",ko) or not 4<=len(norm_name(ko))<=120:ko=""
    proposals=[]
    if isinstance(original,str) and original.strip():proposals.append((original.strip(),ko,"title_fallback" if row.get("name_method")=="title_fallback" else "model"))
    proposals.extend((n,"","title_fallback") for n in title_name_candidates(doc))
    diagnostics=[]
    for original,gloss,method in proposals:
        name=norm_name(original)
        if len(name)<6 or len(name)>120 or len(name.split())<2 or not any(x[:1].isupper() for x in original.split()):
            diagnostics.append("name_shape");continue
        if name not in title:
            diagnostics.append("name_not_in_title");continue
        p=next((p for p in index.by_source[key] if name in norm_name(p.text)),None)
        if p is None:
            diagnostics.append("name_not_in_original");continue
        return {"named_subject_original":original,"named_subject_ko":gloss,
                "name_aliases":name_variants(original,gloss),"name_passage_id":p.id,
                "name_method":method,"name_diagnostic":"accepted"}
    return {"name_diagnostic":diagnostics[0] if diagnostics else "no_title_or_model_name"}




def decode_cards(rows,choices,keys):
    """No text generated by a model can enter the card, and null stays null.
    Keep the real facets of a partially malformed card; never substitute a
    random passage for a missing outcome or method."""
    rows=rows if isinstance(rows,dict) else {}
    cards={};invalid={}
    for key in keys:
        row=rows.get(key)
        if not isinstance(row,dict) or set(row)!=set(FACETS)|set(NAME_FIELDS):
            invalid[key]=["card_shape"];continue
        facets={};errors=[]
        for name in FACETS:
            alias=row[name]
            if alias is None:
                continue
            try:
                p=choices.resolve(alias)
                if p.source_key!=key:raise ReviewResponseError("card_wrong_source",source_key=key)
                facets[name]=p.id
            except (ReviewResponseError,TypeError,ValueError):
                errors.append(name)
        cards[key]={"url":choices.index.documents[key]["url"],"facets":facets,
                    **grounded_name(row,key,facets,choices.index)}
        if errors:invalid[key]=errors
    return cards,invalid


def source_type(doc):
    # Conservative bibliographic classification, not automatic qualification.
    text=" ".join(str(doc.get(k,"")) for k in ("publisher","title","url")).casefold()
    if "abstracts with programs" in text or "10.1130/abs/" in text or "conference abstract" in text:
        return "conference_abstract"
    return str(doc.get("kind","unknown"))


def revalidate_cards(index,cards):
    result={}
    for key,doc in index.documents.items():
        card=cards.get(key,{})
        facets={}
        if card.get("url")==doc["url"]:
            for name,pid in card.get("facets",{}).items():
                if name not in FACETS:continue
                try:facets[name]=index.resolve(key,pid).id
                except ReviewResponseError:continue
        names=grounded_name(card if card.get("url")==doc["url"] else {},key,facets,index)
        result[key]={"url":doc["url"],"document_kind":source_type(doc),**names,
                     "case_role":doc.get("case_evidence",{}).get("role","context"),
                     "facets":{name:facets.get(name) for name in FACETS}}
    return result


def alias_cards(cards,choices):
    lookup={pid:alias for alias,(_,pid) in choices.lookup.items()}
    out=deepcopy(cards)
    for card in out.values():
        card["facets"]={name:lookup.get(pid) if pid else None for name,pid in card["facets"].items()}
        if card.get("name_passage_id"):card["name_passage_id"]=lookup.get(card["name_passage_id"])
    return out


def card_diagnostics(cards,invalid):
    return json.dumps({"sources":len(cards),"facet_counts":{key:sum(v is not None for v in row["facets"].values())
                      for key,row in cards.items()},"named_subjects":sum(bool(row.get("named_subject_original")) for row in cards.values()),
                      "name_status":{key:row.get("name_method",row.get("name_diagnostic","missing")) for key,row in cards.items()},
                      "invalid":invalid},ensure_ascii=False)


def mentions_subject(text,name,ko="",aliases=()):
    norm=norm_name(text)
    candidates={name,ko,*aliases}
    for candidate in candidates:
        if not candidate or len(candidate)<4:continue
        if re.search(r"[가-힣]",candidate):
            if candidate.replace(" ","") in norm.replace(" ",""):return True
        elif re.search(r"(?<![\w])"+re.escape(candidate)+r"(?![\w])",norm):
            return True
    return False


def reconcile_named_source_candidates(report,index,cards):
    """If a named selected subject appears in a non-case section but the
    declared originals do not mention that subject, route its actual original
    for independent review. Korean name is only a tentative routing hint.
    Never alter direct case, paraphrase, or bibliographic identity.
    
    The returned source keys are candidates, not citations verified by this
    procedure: whole and claim reviewers still must approve all actual uses.
    """
    changes=[]
    for section in report.get("sections",[]):
        field=section.get("id","")
        if field not in {"01","02","03","03-1","03-2","03-3","03-4","03-5","05","06"}:
            continue
        keys=section.get("source_keys")
        if not isinstance(keys,list) or not all(k in index.documents for k in keys):continue
        for i,paragraph in enumerate(section.get("body",[])):
            text=norm_name(paragraph)
            for key,card in cards.items():
                if key in keys:continue
                name=norm_name(card.get("named_subject_original",""))
                ko=norm_name(card.get("named_subject_ko",""))
                aliases=card.get("name_aliases",[])
                if not name:continue
                if not mentions_subject(text,name,ko,aliases):continue
                if any(mentions_subject(index.documents[k]["title"],name,ko,aliases) for k in keys):
                    continue
                keys.append(key)
                changes.append({"field":f"section.{field}.{i}","candidate":key})
    if changes:
        print("Named source scope candidates: "+json.dumps({"routes":changes,"independent_review_required":True}))
    return changes


def bind_subject_identities(index,cards):
    """Runner-local hints bound to the selected original, not report output.
    Clear any stale name whenever cards or source identity change."""
    for key,doc in index.documents.items():
        doc.pop("draft_subject_identity",None)
        card=cards.get(key,{})
        if card.get("url")!=doc["url"]:continue
        identity=grounded_name(card,key,card.get("facets",{}),index)
        if identity.get("named_subject_original"):
            doc["draft_subject_identity"]=identity


def verify_named_claim_scope(text,supporting_keys,documents,passages=None,*,antecedent=""):
    """Owner title and actual selected anchors, never an unrelated paragraph
    somewhere in the other source. Cross-language aliases are routing cues,
    not permission to infer that a numeric or factual claim is true."""
    claim=norm_name(text)
    owners={}
    for owner,doc in documents.items():
        card=doc.get("draft_subject_identity",{})
        name=norm_name(card.get("named_subject_original",""))
        ko=norm_name(card.get("named_subject_ko",""))
        aliases=card.get("name_aliases",[])
        if name:owners[owner]=(name,ko,aliases)
    named={k for k,args in owners.items() if mentions_subject(claim,*args)}
    if not named and antecedent:
        inherited={k for k,args in owners.items() if mentions_subject(norm_name(antecedent),*args)}
        # Multiple possible antecedents are ambiguous; semantic reviewer decides.
        if len(inherited)==1:named=inherited
    selected=passages or {}
    for owner in named:
        args=owners[owner]
        if owner not in supporting_keys and not any(mentions_subject(p,*args) for k in supporting_keys for p in selected.get(k,[])):
            return owner
    # An anchor from another specifically named project is not automatically
    # valid just because both projects are in the section candidate pool.
    if len(named)==1:
        owner=next(iter(named));args=owners[owner]
        for key in supporting_keys:
            if key!=owner and key in owners and not any(mentions_subject(p,*args) for p in selected.get(key,[])):
                return key
    return ""


# Bounded lexical discovery only: these are original passages offered to the
# planner, not a classifier of the actual claim. Sparse compact views may omit
# methods or caveats even when the extracted original contains them.
FACET_CUES=(
    ("not assessed","not measured","limitation","limited by","uncertaint","not applicable","한계","측정하지","평가하지","불확실"),
    ("study area","study site","study reach","population","study region","연구 대상","조사 대상"),
    ("method","sampling","survey","assess","측정","조사","분석 방법"),
    ("observed","results","compared","increase","decrease","결과","관측","증가","감소"),
    ("completed","completion","ongoing","monitoring","as of","완료","진행","모니터링"),
    ("year","dated","period","date","년","기간"),
)


def expand_card_packet(index,packet):
    result={}
    for key,doc in packet.items():
        present={pid for pid,_ in doc["passages"]}
        extra=[]
        for cues in FACET_CUES:
            candidates=[(sum(cue in p.text.casefold() for cue in cues),p) for p in index.by_source[key]]
            candidates=[(score,p) for score,p in candidates if score and p.id not in present]
            if not candidates:continue
            # Stable selection avoids fabricated excerpts and duplicate IDs.
            _,best=max(candidates,key=lambda pair:(pair[0],-pair[1].start))
            present.add(best.id);extra.append([best.id,best.text])
        result[key]={**doc,"passages":[*doc["passages"],*extra],
                     "partial_view":len(present)!=len(index.by_source[key])}
    return result
