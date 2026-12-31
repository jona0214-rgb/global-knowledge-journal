"""Bounded claim review v2. Qualification/cache policy and original IDs are unchanged."""
from __future__ import annotations

import json
import re
from collections import OrderedDict
from dataclasses import dataclass

from .claim_evidence import KINDS, measurements, validate_claim_batch, number_literals, percentage_literals
from .passage_index import PassageChoices, ReviewResponseError, UnsupportedEvidenceError, strict_object, resolve_claim_verdict
from .source_evidence import EvidenceError
from .quantity_match import quantities, supported_quantities, missing_quantities

BATCH_SIZE = 25
MAX_COMPACT_PASSAGES = 16
MAX_ROUNDS_PER_BATCH = 2
MAX_CLAIM_CALLS = 32
REASONS = ("none","structural_label","insufficient_context","unsupported_claim","wrong_number","wrong_source",
           "overstated_causality","translation_mismatch","missing_evidence","other")
# Signals for conservative review routing, not a factual entailment model.
ENUM_PREFIX = re.compile(r"^\s*\d+[.)]\s+")
EMPIRICAL = re.compile(
    r"\d|(?:증가|감소|상승|하락|향상|저하|유발|초래|입증|증명|확인|개선|악화|발생|측정|관측|발견|기여|방지|억제|촉진|예방|완화|제거|정화|흡수|저장|보호|영향을 주|영향을 미치)"
    r"(?:했|하였|한 것으로|한다|합니다|했으며|하였다|되었|됐다|된다|시키|했다)|"
    r"(?:늘었|줄었|높였|낮췄|높아졌|낮아졌|증가시킨다|감소시킨다|높인다|낮춘다)|"
    r"\b(?:causes?|caused|increased|decreased|proved|demonstrated|measured|found|reduces?|resulted in)\b",re.I)
WORD = re.compile(r"[A-Za-z][A-Za-z0-9-]{2,}|\d+(?:\.\d+)?|[가-힣]{2,}")

def empirical_signal(unit):
    text=unit["text"]
    # Strip only a display ordinal tied to this exact table ID. A year,
    # percentage, numeric outcome or mismatched ordinal is still empirical.
    match=re.fullmatch(r"table\.table_(\d+)\.title",unit["group"])
    if match:
        num=re.escape(match.group(1))
        text=re.sub(r"^\s*(?:<\s*표\s*"+num+r"\s*>|\[\s*표\s*"+num+r"\s*\]|(?:표|Table)\s*"+num+r"\s*[.:])\s*","",text,flags=re.I)
    return bool(EMPIRICAL.search(ENUM_PREFIX.sub("",text)))

def structural_candidate(unit):
    """Only a candidate. The independent AI must still affirm no factual premise."""
    if unit.get("source_usage_reference") is True or unit.get("editorial_label") is True:
        return True
    group,text=unit["group"],unit["text"].strip()
    structural=(group in {"title","subtitle"} or group.startswith(("heading.","keyword."))
        or group.endswith(".title") or text.endswith(("?","？"))
        or text.startswith(("본 리포트","이 리포트","이 보고서","본 보고서")))
    return (structural and not group.startswith(("reading.","source.","quotation"))
            and not measurements(text) and not empirical_signal(unit))

def high_risk(unit):
    group=unit["group"]
    # Broader original context for actual case outcomes, numeric/causal
    # conclusions and bilingual/attributed passages.
    return (empirical_signal(unit) or group.startswith(("section.04.","quotation","reading.","source.")))

def route_batches(units):
    """Keep equal allowed-source sets and risk classes together for larger drafts."""
    if len(units)<=BATCH_SIZE and not any(u.get("route_passage_ids") for u in units):
        return [(units,any(high_risk(u) for u in units))] if units else []
    grouped=OrderedDict()
    for u in units:
        signature=(tuple(sorted(u["source_keys"])),high_risk(u))
        grouped.setdefault(signature,[]).append(u)
    bins=[]
    for (keys,risk),group in grouped.items():
        for n in range(0,len(group),BATCH_SIZE):
            part=group[n:n+BATCH_SIZE]
            compatible=next((b for b in bins if b[1]==risk and len(b[0])+len(part)<=BATCH_SIZE
                and len(b[2]|set(keys))<=3 and (b[2]&set(keys))),None)
            if compatible:
                compatible[0].extend(part);compatible[2].update(keys)
            else:bins.append((list(part),risk,set(keys)))
    return [(rows,risk) for rows,risk,_ in bins]

def field_for(unit):
    group=unit["group"]
    if group.startswith("section."):return group.split(".")[1]
    if group.startswith("heading."):return group.split(".")[1]
    if group=="quotation":return group
    return ""

def numeric_candidate_ids(index,unit):
    """Literal candidate retrieval only; matching digits never proves a fact."""
    nums=measurements(unit["text"])
    percents=percentage_literals(unit["text"])
    if not nums and not percents:return []
    found=set();found_percent=set();ids=[];selected_text=[]
    for key in unit["source_keys"]:
        for passage in index.by_source[key]:
            present=(number_literals(passage.text) | {n for _,n in supported_quantities(passage.text)}) & nums
            pcts=(percentage_literals(passage.text) | {n for u,n in supported_quantities(passage.text) if u=="percent"}) & percents
            if present or pcts:
                ids.append(passage.id)
                selected_text.append(passage.text)
                found.update(present);found_percent.update(pcts)
    return ids if nums<=found and percents<=found_percent and not missing_quantities(unit["text"],selected_text) else []


def claim_packet(index,units,*,expanded=False):
    """Exact bounded original passages, scoped to allowed sources. Full
    originals are retained in index for expansion and artifact verification."""
    keys={k for u in units for k in u["source_keys"]}
    full,_=index.packet(keys=keys)
    if expanded:
        return full
    result={}
    for key,doc in full.items():
        local=[u for u in units if key in u["source_keys"]]
        fields={field_for(u) for u in local}
        words=set(WORD.findall(" ".join(u["text"]+" "+u["context"] for u in local).casefold()))
        passages=index.by_source[key]
        by_id={p.id:i for i,p in enumerate(passages)}
        def score(i):
            words_here=set(WORD.findall(passages[i].text.casefold()))
            return len(words & words_here)
        # Whole review used the complete originals. Prioritize exact anchors
        # for the same field, then cross-section anchors and lexical cues;
        # neither selects facts nor substitutes for semantic review.
        exact=[];general=[]
        requested={pid for u in local for pid in u.get("route_passage_ids",[])}
        numerical={pid for u in local for pid in (u.get("numeric_passage_ids") or numeric_candidate_ids(index,u))}
        preferred=[by_id[pid] for pid in sorted(requested|numerical) if pid in by_id]
        for anchor in (index.documents[key].get("review_anchors") or index.documents[key].get("draft_plan_anchors", [])):
            pid=anchor.get("passage_id")
            if pid not in by_id:continue
            try:index.resolve(key,pid)
            except ReviewResponseError:continue
            (exact if anchor.get("field") in fields else general).append(by_id[pid])
        rank=sorted(range(len(passages)),key=lambda i:(-score(i),i))
        seeds=list(dict.fromkeys(preferred[:8]+sorted(exact,key=lambda i:(-score(i),i))+
                 sorted(general,key=lambda i:(-score(i),i))[:5]+rank[:5]+[0,len(passages)-1]))
        picked=set()
        # Retain adjacent original windows with each selected anchor, so
        # conditions/negation near it are visible. Never join across gaps.
        for i in seeds:
            neighborhood={j for j in (i-1,i,i+1) if 0<=j<len(passages)}
            if len(picked|neighborhood)>MAX_COMPACT_PASSAGES:
                continue
            picked.update(neighborhood)
        if not picked:picked.add(0)
        result[key]={**doc,"passages":[[p.id,p.text] for i,p in enumerate(passages) if i in picked],
                     "partial_view":len(picked)<len(passages)}
    return result

def choice_schema(choices,units):
    # Discriminated branches prevent the actual false-rejection pairing
    # (nonclaim + unsupported + structural_label), rather than relying
    # only on prose instructions. Share definitions across identical routes.
    defs={**choices.defs,
          "claim_factual_kind":{"type":"string","enum":["fact","interpretation","hypothesis"]},
          "claim_reject_reason":{"type":"string","enum":[r for r in REASONS if r not in {"none","structural_label"}]}}
    fields={}
    for unit in units:
        eligible=structural_candidate(unit)
        keys=sorted(set(unit["source_keys"]))
        route="claim_row_"+"_".join(keys)+("_structural" if eligible else "_factual")
        if route not in defs:
            options=choices.options(set(keys))
            def branch(status,kind,reason,detail):
                return strict_object({"kind":kind,
                    "status":{"type":"string","enum":[status]},
                    "reason_code":reason,"detail":detail,
                    "passage_ids":{"type":"array","items":options,
                        **({"minItems":1} if status=="supported" else {"maxItems":0} if status=="not_applicable" else {})}})
            factual={"$ref":"#/$defs/claim_factual_kind"}
            reject={"$ref":"#/$defs/claim_reject_reason"}
            branches=[
                branch("supported",factual,{"type":"string","enum":["none"]},{"type":"string","enum":[""]}),
                branch("unsupported",factual,reject,{"type":"string"}),
                branch("insufficient_context",factual,reject,{"type":"string"})]
            if eligible:
                branches.append(branch("not_applicable",{"type":"string","enum":["nonclaim"]},
                    {"type":"string","enum":["structural_label"]},{"type":"string"}))
            defs[route]={"anyOf":branches}
        fields[unit["id"]]={"$ref":"#/$defs/"+route}
    return {**strict_object({"claims":strict_object(fields)}),"$defs":defs}

@dataclass
class BatchResult:
    passed: dict
    unresolved: dict

def issue(unit,code,detail,kind):
    return {"field":unit["id"],"code":code,"detail":str(detail)[:500],"classification":kind}

def evaluate_rows(value,choices,units,documents,*,expanded):
    """Verify each row independently. Never accept an invalid ID or missing proof.
    Valid same-batch rows survive malformed or unsupported sibling rows."""
    rows=value.get("claims") if isinstance(value,dict) else None
    rows=rows if isinstance(rows,dict) else {}
    known={u["id"] for u in units}
    extra=set(rows)-known
    passed={};unresolved={}
    for u in units:
        uid=u["id"]
        row=rows.get(uid)
        try:
            if not isinstance(row,dict) or set(row)!={"kind","status","reason_code","detail","passage_ids"}:
                raise ReviewResponseError("claim_result_shape",uid)
            kind,status,reason,detail,aliases=(row[k] for k in ("kind","status","reason_code","detail","passage_ids"))
            if (kind not in KINDS or not isinstance(detail,str) or not isinstance(aliases,list)
                    or reason not in REASONS or status not in {"supported","not_applicable","unsupported","insufficient_context"}):
                raise ReviewResponseError("claim_result_shape",uid)
            if status=="not_applicable":
                if kind!="nonclaim" or not structural_candidate(u) or aliases or reason!="structural_label":
                    raise ReviewResponseError("claim_nonclaim_ineligible",uid)
                audit=validate_claim_batch([u],documents,{"claims":[{"id":uid,"kind":"nonclaim","supported":True,
                    "issue":"","anchors":[]} ]})[0]
                audit["verdict"]="not_applicable"
                passed[uid]=audit
                continue
            if status!="supported":
                # Partial original views are expanded once for any unresolved
                # semantic claim. A full-view rejection is kept for repair.
                if reason in {"none","structural_label"} or kind=="nonclaim":
                    raise ReviewResponseError("claim_rejection_reason_invalid",uid)
                classification="context" if status=="insufficient_context" else "semantic"
                unresolved[uid]=issue(u,reason,detail,classification)
                continue
            if kind=="nonclaim" or reason!="none" or detail or not aliases:
                raise ReviewResponseError("claim_supported_contract",uid)
            links=[];seen=set()
            for alias in aliases:
                p=choices.resolve(alias,uid)
                if p.source_key not in u["source_keys"]:
                    raise ReviewResponseError("claim_source_not_allowed",uid,p.source_key)
                if p.id not in seen:
                    links.append({"source_key":p.source_key,"assertion":u["text"],"passage_id":p.id})
                    seen.add(p.id)
            old={"claims":[{"id":uid,"kind":kind,"supported":True,"issue":"","anchors":links}]}
            audit=validate_claim_batch([u],documents,resolve_claim_verdict([u],choices.index,old,choices.shown))[0]
            audit["verdict"]="supported";passed[uid]=audit
        except UnsupportedEvidenceError as exc:
            unresolved[uid]=issue(u,exc.code,str(exc),"semantic")
        except (ReviewResponseError,EvidenceError,TypeError,KeyError,ValueError) as exc:
            unresolved[uid]=issue(u,getattr(exc,"code","claim_result_invalid"),"Malformed or incompatible evidence result","format")
    # Do not use unknown rows; if every actual row passed despite extra IDs,
    # still require a clean response for the first actual unit.
    if extra and not unresolved and units:
        u=units[0];passed.pop(u["id"],None)
        unresolved[u["id"]]=issue(u,"claim_extra_id","Unknown unit ID returned","format")
    return BatchResult(passed,unresolved)

def validate_audit_v2(unit,item):
    """Independent local publication-gate invariant for newly generated reports."""
    if item.get("verdict")=="not_applicable":
        if item.get("kind")!="nonclaim" or item.get("anchors") or not structural_candidate(unit):
            raise EvidenceError("invalid nonclaim audit")
    elif item.get("verdict")=="supported":
        if item.get("kind")=="nonclaim" or not item.get("anchors"):
            raise EvidenceError("invalid supported audit")
    else:
        raise EvidenceError("missing claim verdict")
