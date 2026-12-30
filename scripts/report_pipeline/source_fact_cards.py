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
    "Do not attach a source merely because it is selected. Keep each source's exact identifier in the section's source_keys and paragraph aliases. "
    "If evidence is missing, omit the optional claim or explicitly state the limitation; never add filler or invented quantitative details."
)
REVIEW_SCOPE_POLICY=(
    "Verify the measured object and scope in addition to literal numbers. The same number associated with a different entity, "
    "unit, population, period or comparison is NOT support. A related project or regional example cannot establish a universal conclusion. "
    "Distinguish a project objective or estimated benefit from a measured outcome, construction completion from subsequent monitoring, "
    "and a publication date from an observation date. For named cases, require an allowed source directly about that case. "
    "If another selected original is the real source, reject wrong_source rather than accepting the wrong citation. "
    "Do not require invented detail or treat a conference abstract's unstated information as proven."
)


NAME_FIELDS=("named_subject_original","named_subject_ko")

def norm_name(text):
    return " ".join(re.findall(r"[^\W_]+",unicodedata.normalize("NFKC",str(text)).casefold()))

def card_schema(choices,keys):
    names={name:{"anyOf":[{"type":"string"},{"type":"null"}]} for name in NAME_FIELDS}
    return strict_object({key:strict_object({**{name:{"anyOf":[choices.options({key}),{"type":"null"}]} for name in FACETS},**names})
                          for key in keys})

def grounded_name(row,key,facets,index):
    """A proposed name is useful only for a specific literal publisher title
    AND exact subject passage. Translated spellings remain routing hints."""
    original=row.get("named_subject_original");ko=row.get("named_subject_ko")
    if not isinstance(original,str) or not isinstance(ko,str) or not facets.get("subject_scope"):
        return {}
    original=original.strip();ko=ko.strip();name=norm_name(original)
    # Do not infer names from generic single common nouns or from model prose.
    if len(name)<6 or len(name)>120 or len(norm_name(ko))<4 or len(ko)>120 or not re.search(r"[가-힣]",ko):
        return {}
    if not any(x[:1].isupper() for x in original.split()) or len(name.split())<2:
        return {}
    passage=index.resolve(key,facets["subject_scope"])
    if name not in norm_name(index.documents[key]["title"]) or name not in norm_name(passage.text):
        return {}
    return {"named_subject_original":original,"named_subject_ko":ko}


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
        names=grounded_name(card,key,facets,index)
        result[key]={"url":doc["url"],"document_kind":source_type(doc),**names,
                     "case_role":doc.get("case_evidence",{}).get("role","context"),
                     "facets":{name:facets.get(name) for name in FACETS}}
    return result


def alias_cards(cards,choices):
    lookup={pid:alias for alias,(_,pid) in choices.lookup.items()}
    out=deepcopy(cards)
    for card in out.values():
        card["facets"]={name:lookup.get(pid) if pid else None for name,pid in card["facets"].items()}
    return out


def card_diagnostics(cards,invalid):
    return json.dumps({"sources":len(cards),"facet_counts":{key:sum(v is not None for v in row["facets"].values())
                      for key,row in cards.items()},"named_subjects":sum(bool(row.get("named_subject_original")) for row in cards.values()),
                      "invalid":invalid},ensure_ascii=False)


def mentions_subject(text,name,ko):
    norm=norm_name(text)
    return bool(name and ko and (name in norm or ko.replace(" ","") in norm.replace(" ","")))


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
                if not name or not ko:continue
                if not mentions_subject(text,name,ko):continue
                if any(mentions_subject(index.documents[k]["document_text"],name,ko) for k in keys):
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
        if identity:
            doc["draft_subject_identity"]=identity


def verify_named_claim_scope(text,supporting_keys,documents):
    """Reject a factual claim about an explicitly identified selected subject
    when NONE of its cited originals even mentions that subject. A name match
    is never sufficient for approval: independent semantic checks still apply.
    """
    claim=norm_name(text)
    for owner,doc in documents.items():
        card=doc.get("draft_subject_identity",{})
        name=norm_name(card.get("named_subject_original",""))
        ko=norm_name(card.get("named_subject_ko",""))
        if not mentions_subject(claim,name,ko):continue
        if owner in supporting_keys:continue
        if any(mentions_subject(documents[key]["document_text"],name,ko) for key in supporting_keys):
            continue
        return owner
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
