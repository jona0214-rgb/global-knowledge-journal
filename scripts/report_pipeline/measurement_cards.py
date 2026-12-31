"""Source-only numeric evidence selection.
Code owns occurrence IDs, exact original clause IDs, offsets and hashes.
The model selects IDs; it never has to reproduce original text. Optional
labels and qualifiers are not independent proof of a factual assertion.
"""
from __future__ import annotations
from collections import Counter, defaultdict
import hashlib
import re
from .quantity_match import quantity_occurrences
from .passage_index import strict_object
from .source_evidence import EvidenceError

TEMPORAL={"calendar_year","year","month","day","hour","minute","second"}
STATUSES=("observed","estimated","expected","target","baseline","general","date_or_duration","unclear")
INSTRUCTIONS=(
    "Build source_measurements solely from the supplied original candidates, not a report. "
    "Select useful occurrence_id and metric_clause_id ONLY from that candidate's metric_clause_ids. The short c0/c1 aliases are local to the selected occurrence; c0 identifies its exact numeric clause. "
    "For quantitative outcomes the numeric clause already contains the measurement. For a date/duration preface, select the actual event clause in the same sentence if offered. "
    "Never transfer a number to an adjacent different metric. The code retrieves all original words from the chosen IDs. "
    "metric_ko is an optional Korean description, NOT the evidence; use null if unclear. "
    "For time_clause_id, comparator_clause_id, context_clause_id select ONLY a supplied clause ID of the SAME occurrence, or null when absent or uncertain. "
    "Do not quote or paraphrase original strings in these ID fields. Do not invent a timeframe, comparator, condition or outcome. "
    "Classify result_status: observed, estimated, expected, target, baseline, general, date_or_duration, or unclear. "
    "An unknown optional condition or status does not invalidate the original numeric clause; do not present it as established. "
    "Prioritize an explicit past date and its actual event clause (authorization, construction start, completion or observation), not a neighboring date or method. "
    "For lengths use the literal unit and attached measured object; mile and square mile are different. "
    "Omit candidates whose measured object/event cannot be established from the offered original. No forced coverage of every candidate."
)

QUALIFIERS=("context","time","comparator")
WIRE_FIELDS={"occurrence_id","metric_clause_id","metric_ko","result_status",*(k+"_clause_id" for k in QUALIFIERS)}


def sha(text):return hashlib.sha256(text.encode("utf-8")).hexdigest()

# Split punctuation, not decimal points or thousands separators. A comma can
# contain a condition before the measurement; the enclosing passage remains
# available for time/comparator, but cannot supply a different measured object.
def clause_bounds(text,start,end):
    cuts=[0]
    for m in re.finditer(r"[,，;；.!?。！？\n|]",text):
        i=m.start()
        if m.group() in {",","."} and i>0 and i+1<len(text) and text[i-1].isdigit() and text[i+1].isdigit():continue
        if start<=i<end:continue
        cuts.extend((i,i+1))
    # Separate coordinated independent predicates without splitting compound
    # metric names (e.g. "species richness and structural diversity").
    for m in re.finditer(r"\s+(?:and|while|whereas|but)\s+(?=[^,;.!?]{1,100}\b(?:increased|decreased|rose|fell|expanded|declined|improved|was|were|grew|reached|remained|changed)\b)",text,re.I):
        if not (start<m.end() and end>m.start()):
            if re.search(r"\b(?:increased|decreased|rose|fell|expanded|declined|improved|was|were|grew|reached|remained|changed)\b",text[max(0,m.start()-110):m.start()],re.I):
                cuts.extend((m.start(),m.end()))
    # Korean independent predicate endings separate neighboring assertions
    # even when the author omitted a comma. Do not split noun conjunctions.
    for m in re.finditer(r"(?:했으며|되었으며|됐으며|나타났으며|했고|되었고|됐고|나타났고|하였고|하였으며|했지만|됐지만|반면에)\s+",text):
        if not (start<m.end() and end>m.start()):
            cuts.append(m.end())
    cuts.append(len(text))
    lo=max(k for k in cuts if k<=start);hi=min(k for k in cuts if k>=end)
    while lo<start and text[lo].isspace():lo+=1
    while hi>end and text[hi-1].isspace():hi-=1
    return lo,hi

def sentence_bounds(text,start,end):
    """Sentence rather than arbitrary overlapping passage for date-to-event linkage."""
    cuts=[0,len(text)]
    for m in re.finditer(r"[.!?。！？\n]",text):
        i=m.start()
        if m.group()=="." and i>0 and i+1<len(text) and text[i-1].isdigit() and text[i+1].isdigit():continue
        if start<=i<end:continue
        cuts.extend((i,i+1))
    return max(x for x in cuts if x<=start),min(x for x in cuts if x>=end)


def span_id(key,lo,hi,text):
    return f"{key}.c.{lo}.{hi}.{sha(text)[:12]}"


def clause_choices(p,c,raw):
    """Exact bounded original pieces. The numeric clause is canonical, and
    temporal prefixes may additionally point to event clauses in the same
    actual sentence. Non-temporal metrics may never choose another clause."""
    spans={}
    def add(lo,hi):
        while lo<hi and raw[lo].isspace():lo+=1
        while hi>lo and raw[hi-1].isspace():hi-=1
        if not p.start<=lo<hi<=p.end:return None
        text=raw[lo:hi]
        cid=span_id(p.source_key,lo,hi,text)
        spans[cid]={"clause_id":cid,"start":lo,"end":hi,"text":text}
        return cid
    own=add(c["clause_start"],c["clause_end"])
    # Sample token positions, not model-authored phrases. Using the actual
    # clause parser preserves punctuation-separated adjacent predicates.
    for m in re.finditer(r"[^\W_]+",p.text):
        if m.group().casefold() in {"and","but","while","whereas"}:continue
        lo,hi=clause_bounds(p.text,m.start(),m.start()+1)
        add(p.start+lo,p.start+hi)
    # Keep all exact pieces in the bounded passage, sorted by distance from
    # the numeric occurrence. Avoid a global enum of arbitrary source text.
    near=sorted(spans,key=lambda cid:(cid!=own,abs(spans[cid]["start"]-c["start"]),spans[cid]["start"]))
    near=near[:12]
    if c["quantity_type"] in TEMPORAL:
        nlo,nhi=sentence_bounds(p.text,c["start"]-p.start,c["end"]-p.start);nlo+=p.start;nhi+=p.start
        eligible=[cid for cid in near if nlo<=spans[cid]["start"]<spans[cid]["end"]<=nhi]
        metric_ids=[cid for cid in [own]+[cid for cid in eligible if cid!=own]
                    if not temporal_prefix_only(c,spans[cid])]
    else:metric_ids=[own]
    # Short aliases are scoped to the occurrence ID, so structured output
    # never needs thousands of duplicated long IDs. Stable clause IDs remain
    # in the code ledger and the final proof.
    alias={cid:f"c{i}" for i,cid in enumerate(near)}
    return alias[own],[alias[cid] for cid in metric_ids],{alias[cid]:spans[cid] for cid in near}


def temporal_prefix_only(c,span):
    """Recognize obvious date-only prefixes; do not classify arbitrary
    language by word count. A duration like 'after restoration' carries an
    event, so it is not treated as an empty temporal prefix."""
    text=span["text"].casefold().replace(c["literal"].casefold()," ")
    text=re.sub(r"\b(?:in|on|at|by|as|of|since|before|after|during|around|approximately|early|late|the|year|years|month|months|day|days|january|february|march|april|may|june|july|august|september|october|november|december)\b"," ",text)
    text=re.sub(r"[\d\s,.:;()–—/\-]+|(?:년|개월|월|일|전|후|경|당시|이전|이후|초|말|부터|까지|에는|에|의)","",text)
    return not re.search(r"[^\W\d_]",text)


def report_occurrences(unit):
    return {f"q{i+1}":o for i,o in enumerate(quantity_occurrences(unit["text"]))}

def candidates(choices,units=None,limit_per_source=24,preferred_ids=None):
    targets=None if units is None else {k:{(o["kind"],o["value"]) for u in units if k in u["source_keys"] for o in report_occurrences(u).values()} for k in choices.packet}
    rows={};counts=defaultdict(int);preferred=set(preferred_ids or ())
    from .event_cards import PHASES,has_length_object
    def priority(item):
        key,pid=item[1];text=choices.index.by_id[pid].text
        explicit=any(pat.search(text) for _,pat in PHASES) or has_length_object(text)
        return (not explicit,pid not in preferred)
    for alias,(key,pid) in sorted(choices.lookup.items(),key=priority):
        p=choices.resolve(alias)
        for q in quantity_occurrences(p.text,include_bare_dates=True):
            if targets is not None and (q["kind"],q["value"]) not in targets[key]:continue
            # Determine clause on the surrounding original, not a clipped
            # review window. Skip a clipped clause rather than assigning its
            # number to an incomplete subject. The index has overlap.
            raw=choices.index.documents[key]["document_text"]
            base=max(0,p.start+q["start"]-240);stop=min(len(raw),p.start+q["end"]+240)
            lo,hi=clause_bounds(raw[base:stop],p.start+q["start"]-base,p.start+q["end"]-base)
            lo+=base-p.start;hi+=base-p.start
            if lo<0 or hi>len(p.text):continue
            # Use absolute original offsets. Overlapping windows representing
            # the identical occurrence/clause share the same stable ID.
            s,e=p.start+q["start"],p.start+q["end"];cl,ch=p.start+lo,p.start+hi
            clause=p.text[lo:hi]
            oid=f"{key}.{s}.{e}.{sha(clause)[:12]}"
            if oid in rows:
                rows[oid]["passage_aliases"].append(alias);continue
            if counts[key]>=limit_per_source:continue
            card={"occurrence_id":oid,"source_key":key,"passage_id":pid,"passage_alias":alias,"passage_aliases":[alias],
                  "quantity_type":q["kind"],"value":q["value"],"start":s,"end":e,"clause_start":cl,"clause_end":ch,
                  "literal":p.text[q["start"]:q["end"]],"clause":clause,"clause_sha256":sha(clause)}
            own,eligible,spans=clause_choices(p,card,raw)
            if own is None or not eligible:continue
            counts[key]+=1
            card.update(numeric_clause_id=own,metric_clause_ids=eligible,clause_choices=spans)
            rows[oid]=card
    return rows

def wire_rows(rows):
    result=[]
    for r in rows.values():
        row={k:v for k,v in r.items() if k not in {"passage_id","clause_sha256"}}
        # Final reviewer needs only already selected evidence, not all the
        # source-only choices. The original passage is independently visible.
        if "metric_clause_id" in row:
            row.pop("metric_clause_ids",None);row.pop("clause_choices",None)
        else:
            row["clause_choices"]={cid:span["text"] for cid,span in row["clause_choices"].items()}
        result.append(row)
    return result


def measurement_schema(rows):
    if not rows:return {"type":"array","maxItems":0,"items":{"type":"string"}}
    ids=list(dict.fromkeys(cid for r in rows.values() for cid in r["clause_choices"]))
    metric_ids=list(dict.fromkeys(cid for r in rows.values() for cid in r["metric_clause_ids"]))
    optional={"anyOf":[{"type":"string","enum":ids},{"type":"null"}]}
    return {"type":"array","maxItems":min(48,len(rows)),"items":strict_object({
        "occurrence_id":{"type":"string","enum":list(rows)},
        "metric_clause_id":{"type":"string","enum":metric_ids},
        "metric_ko":{"anyOf":[{"type":"string"},{"type":"null"}]},
        **{k+"_clause_id":optional for k in QUALIFIERS},
        "result_status":{"type":"string","enum":list(STATUSES)}})}


def decode_measurements(value,choices,rows):
    """Core provenance is mandatory; optional fields can be absent. Invalid
    optional choices are removed and logged, not used as evidence. A genuine
    unknown is not mislabeled as a source rejection."""
    good={};issues={};seen=set()
    if not isinstance(value,list):return good,{"response":{"row":"measurement_shape"}}
    for i,item in enumerate(value):
        if not isinstance(item,dict):issues[f"row_{i}"]={"row":"measurement_shape"};continue
        oid=item.get("occurrence_id")
        if not isinstance(oid,str) or oid not in rows:
            issues[f"row_{i}"]={"occurrence_id":"unknown_occurrence"};continue
        if oid in seen:
            good.pop(oid,None);issues[oid]={"occurrence_id":"duplicate_occurrence"};continue
        seen.add(oid)
        if set(item)!=WIRE_FIELDS:
            issues[oid]={"row":"measurement_shape"};continue
        c=rows[oid];p=choices.resolve(c["passage_alias"]);spans=c["clause_choices"];warn={}
        mid=item["metric_clause_id"]
        if not isinstance(mid,str) or mid not in c["metric_clause_ids"]:
            reason="unknown_metric_clause"
            if isinstance(mid,str) and mid in spans:
                reason="temporal_event_missing" if c["quantity_type"] in TEMPORAL and temporal_prefix_only(c,spans[mid]) else "wrong_metric_scope"
            issues[oid]={"metric_clause_id":reason};continue
        metric=spans[mid]
        raw=choices.index.documents[c["source_key"]]["document_text"]
        if raw[metric["start"]:metric["end"]]!=metric["text"] or metric["clause_id"]!=span_id(c["source_key"],metric["start"],metric["end"],metric["text"]):
            issues[oid]={"metric_clause_id":"stale_metric_clause"};continue
        temporal=c["quantity_type"] in TEMPORAL
        if temporal and temporal_prefix_only(c,metric):
            issues[oid]={"metric_clause_id":"temporal_event_missing"};continue
        ko=item["metric_ko"]
        if ko is None:ko=""
        elif not isinstance(ko,str) or not 2<=len(ko.strip())<=120 or not re.search("[가-힣]",ko):
            ko="";warn["metric_ko"]="unusable_label"
        status=item["result_status"]
        if status not in STATUSES:
            status="unclear";warn["result_status"]="unknown_status"
        # No original text is ever supplied by the model. Read selected
        # qualifiers back from the same passage. Temporal values themselves
        # establish their literal time occurrence (not the event's meaning).
        qualifier_proofs={}
        for k in QUALIFIERS:
            cid=item[k+"_clause_id"]
            span=spans.get(cid) if isinstance(cid,str) else None
            if cid is not None and span is None:warn[k+"_clause_id"]="unknown_qualifier_clause"
            if span is not None and (not p.start<=span["start"]<span["end"]<=p.end or raw[span["start"]:span["end"]]!=span["text"] or span["clause_id"]!=span_id(c["source_key"],span["start"],span["end"],span["text"])):
                span=None;warn[k+"_clause_id"]="stale_qualifier_clause"
            if k=="time" and temporal:
                if span is not None and not span["start"]<=c["start"]<c["end"]<=span["end"]:
                    warn["time_clause_id"]="wrong_temporal_occurrence";span=None
                if span is None:span=spans[c["numeric_clause_id"]]
            qualifier_proofs.update({k+"_clause_id":span["clause_id"] if span else None,
                                     k+"_original":span["text"] if span else None,
                                     k+"_start":span["start"] if span else None,k+"_end":span["end"] if span else None})
        good[oid]={**{k:v for k,v in c.items() if k not in {"passage_alias","passage_aliases","clause_choices","metric_clause_ids"}},
                   "url":choices.index.documents[c["source_key"]]["url"],"metric_clause_id":metric["clause_id"],
                   "numeric_clause_id":spans[c["numeric_clause_id"]]["clause_id"],
                   "metric_original":metric["text"],"metric_ko":ko,
                   "metric_start":metric["start"],"metric_end":metric["end"],**qualifier_proofs,"result_status":status}
        if warn:issues[oid]=warn
    return good,issues


def seed_explicit_measurements(choices,rows,approved=None):
    """Source-only exact literal routing, never a semantic claim approval.
    Preserve ordinary AI-approved cards. For a clear event use the actual
    date-containing clause rather than an unrelated neighboring metric.
    For a literal length/object keep status unknown unless already established.
    """
    from .event_cards import explicit_event_role,has_length_object
    out=dict(approved or {});added=[]
    for oid,c in rows.items():
        own=c["numeric_clause_id"]
        if own not in c["metric_clause_ids"]:continue
        clause=c["clause_choices"][own]["text"]
        event=explicit_event_role(clause,c["value"]) if c["quantity_type"]=="calendar_year" else ""
        length=c["quantity_type"] in {"mile","mile2"} and has_length_object(clause)
        if not (event or length):continue
        if oid in out:
            if not event or out[oid]["metric_original"]==clause:continue
        row={"occurrence_id":oid,"metric_clause_id":own,"metric_ko":None,
             "context_clause_id":None,"time_clause_id":own if event else None,
             "comparator_clause_id":None,"result_status":"date_or_duration" if event else "unclear"}
        accepted,_=decode_measurements([row],choices,rows)
        if oid in accepted:
            out[oid]=accepted[oid];added.append({"source_key":c["source_key"],"occurrence_id":oid,"role":event or "literal_length"})
    return out,added


def measurement_diagnostics(cards,issues,rows):
    """No model text or original text logged: only field-specific reasons and
    stable opaque occurrence IDs. Optional warnings are separate from blocks."""
    fields=Counter(f"{field}:{code}" for fs in issues.values() for field,code in fs.items())
    return {"candidates":len(rows),"approved":len(cards),
            "blocked":sum(oid not in cards for oid in issues),"approved_with_warnings":sum(oid in cards for oid in issues),
            "not_selected":sum(oid not in cards and oid not in issues for oid in rows),
            "field_reasons":dict(fields),"issues":issues}


def revalidate_measurements(index,cards):
    good={}
    for oid,c in cards.items():
        try:
            p=index.resolve(c["source_key"],c["passage_id"])
            packet={c["source_key"]:{"passages":[[p.id,p.text]]}}
            from .passage_index import PassageChoices
            choices=PassageChoices(index,packet)
            rows=candidates(choices,limit_per_source=10000)
            value={k:c[k] for k in WIRE_FIELDS};value["metric_ko"]=value["metric_ko"] or None
            aliases={span["clause_id"]:alias for alias,span in rows[oid]["clause_choices"].items()}
            for field in ("metric_clause_id",*(k+"_clause_id" for k in QUALIFIERS)):
                if value[field] is not None:value[field]=aliases[value[field]]
            accepted,_=decode_measurements([value],choices,rows)
            if accepted.get(oid)==c and c["url"]==index.documents[c["source_key"]]["url"]:good[oid]=c
        except (KeyError,ValueError,TypeError,EvidenceError):continue
    return good


def bind_inventory(index,cards):
    for d in index.documents.values():d.pop("draft_measurements",None)
    for oid,c in revalidate_measurements(index,cards).items():index.documents[c["source_key"]].setdefault("draft_measurements",{})[oid]=c

def inventory(index):
    return {oid:c for d in index.documents.values() for oid,c in d.get("draft_measurements",{}).items()}

def approved_rows(choices,units=None,limit_per_source=120):
    approved=inventory(choices.index)
    rows=candidates(choices,units,limit_per_source,preferred_ids={c["passage_id"] for c in approved.values()})
    result={}
    for oid,r in rows.items():
        if oid not in approved:continue
        c=approved[oid]
        # The selected passage must also contain the source-only qualifiers.
        alias=next((a for a in r["passage_aliases"] if choices.lookup[a][1]==c["passage_id"]),None)
        if alias is None:continue
        result[oid]={**r,"passage_alias":alias,"passage_aliases":[alias],"passage_id":c["passage_id"],
                     **{k:c[k] for k in ("numeric_clause_id","metric_clause_id","metric_original","metric_ko","context_original","time_original","comparator_original","result_status",*(k+"_clause_id" for k in QUALIFIERS))}}
    return result
