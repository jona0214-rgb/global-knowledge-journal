"""Source-only measurement inventory. A number is an occurrence, not a value
set. A source adjudicator sees only the original, never a report claim. Its
literal measured-object phrase must lie inside that occurrence's local clause.
A later independent reviewer must compare the report to this bound inventory.
"""
from __future__ import annotations
from collections import defaultdict
import hashlib
import re
from .quantity_match import quantity_occurrences, UNITS, _normalized
from .passage_index import strict_object
from .source_evidence import EvidenceError

TEMPORAL={"calendar_year","year","month","day","hour","minute","second"}
STATUSES=("observed","estimated","expected","target","baseline","general","date_or_duration","unclear")
INSTRUCTIONS=(
    "Build source_measurements only FROM the supplied original candidate clauses, not the future report. "
    "Choose useful quantities using ONLY the supplied occurrence_id. For each, metric_original MUST be a short exact literal "
    "substring of that occurrence's clause naming the measured object. For a date/duration ONLY, the actual event can be in the same enclosing passage when the numeric clause is a time preface; then time_original must contain the exact time occurrence. Never take a measurement object "
    "from the next clause merely because it is discussed nearby. metric_ko is a faithful short Korean label, not a new finding. "
    "Set context_original to an exact contiguous original passage substring giving relevant conditions if present, otherwise null. "
    "Set time_original and comparator_original to exact original substrings identifying observation/event period and baseline/comparator respectively, or null if not stated. "
    "Classify result_status: observed, estimated, expected, target, baseline, general, date_or_duration, or unclear. "
    "Do not infer a result, invent a comparator or transfer a measurement to a related metric. Omit candidates lacking identifiable evidence."
)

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

def report_occurrences(unit):
    return {f"q{i+1}":o for i,o in enumerate(quantity_occurrences(unit["text"]))}

def candidates(choices,units=None,limit_per_source=24,preferred_ids=None):
    targets=None if units is None else {k:{(o["kind"],o["value"]) for u in units if k in u["source_keys"] for o in report_occurrences(u).values()} for k in choices.packet}
    rows={};counts=defaultdict(int);preferred=set(preferred_ids or ())
    for alias,(key,pid) in sorted(choices.lookup.items(),key=lambda x:x[1][1] not in preferred):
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
            counts[key]+=1
            rows[oid]={"occurrence_id":oid,"source_key":key,"passage_id":pid,"passage_alias":alias,"passage_aliases":[alias],
                        "quantity_type":q["kind"],"value":q["value"],"start":s,"end":e,"clause_start":cl,"clause_end":ch,
                        "literal":p.text[q["start"]:q["end"]],"clause":clause,"clause_sha256":sha(clause)}
    return rows

def wire_rows(rows):
    return [{k:v for k,v in r.items() if k not in {"passage_id","clause_sha256"}} for r in rows.values()]

def measurement_schema(rows):
    if not rows:return {"type":"array","maxItems":0,"items":{"type":"string"}}
    return {"type":"array","maxItems":min(48,len(rows)),"items":strict_object({
        "occurrence_id":{"type":"string","enum":list(rows)},
        "metric_original":{"type":"string"},"metric_ko":{"type":"string"},
        **{k:{"anyOf":[{"type":"string"},{"type":"null"}]} for k in ("context_original","time_original","comparator_original")},
        "result_status":{"type":"string","enum":list(STATUSES)}})}

def decode_measurements(value,choices,rows):
    good={};invalid={};duplicates=set()
    if not isinstance(value,list):return good,{"response":"measurement_shape"}
    for item in value:
        if not isinstance(item,dict):continue
        oid=item.get("occurrence_id")
        if not isinstance(oid,str) or oid not in rows:invalid["unknown"]="unknown_occurrence";continue
        if oid in good or oid in duplicates:
            good.pop(oid,None);duplicates.add(oid);invalid[oid]="duplicate_occurrence";continue
        c=rows[oid];p=choices.resolve(c["passage_alias"])
        metric=item.get("metric_original");ko=item.get("metric_ko");status=item.get("result_status")
        qualifiers={k:item.get(k+"_original") for k in ("context","time","comparator")}
        temporal=c["quantity_type"] in TEMPORAL
        metric_scope=p.text if temporal else c["clause"]
        if (set(item)!={"occurrence_id","metric_original","metric_ko","context_original","time_original","comparator_original","result_status"} or
            not isinstance(metric,str) or len(metric.strip())<2 or metric not in metric_scope or
            not re.search(r"[^\W\d_]",metric) or metric.strip()==c["literal"].strip() or _normalized(metric.strip()) in UNITS or
            not isinstance(ko,str) or not 2<=len(ko.strip())<=120 or not re.search("[가-힣]",ko) or
            any(v is not None and (not isinstance(v,str) or not v.strip() or v not in p.text) for v in qualifiers.values()) or status not in STATUSES or status=="unclear"):
            invalid[oid]="measurement_unbound";continue
        m=(c["clause_start"]+c["clause"].index(metric) if metric in c["clause"] else p.start+p.text.index(metric))
        qualifier_proofs={}
        for k,v in qualifiers.items():
            possible=[p.start+m.start() for m in re.finditer(re.escape(v),p.text)] if v else []
            start=min(possible,key=lambda x:(not x<=c["start"]<c["end"]<=x+len(v),abs(x-c["start"]))) if possible else None
            qualifier_proofs.update({k+"_original":v,k+"_start":start,k+"_end":start+len(v) if v else None})
        # Dates/time prefixes may name the event in the immediately enclosing
        # original passage. Require the exact date/duration occurrence in the
        # selected temporal qualifier; quantitative outcomes never use this exception.
        if temporal and not c["clause_start"]<=m<m+len(metric)<=c["clause_end"]:
            if not (qualifier_proofs["time_start"] is not None and qualifier_proofs["time_start"]<=c["start"]<c["end"]<=qualifier_proofs["time_end"]):
                invalid[oid]="temporal_event_unbound";continue
        good[oid]={**{k:v for k,v in c.items() if k not in {"passage_alias","passage_aliases"}},
                   "url":choices.index.documents[c["source_key"]]["url"],"metric_original":metric,"metric_ko":ko,
                   "metric_start":m,"metric_end":m+len(metric),**qualifier_proofs,"result_status":status}
    return good,invalid

def revalidate_measurements(index,cards):
    good={}
    for oid,c in cards.items():
        try:
            p=index.resolve(c["source_key"],c["passage_id"])
            packet={c["source_key"]:{"passages":[[p.id,p.text]]}}
            from .passage_index import PassageChoices
            choices=PassageChoices(index,packet)
            rows=candidates(choices,limit_per_source=10000)
            values=[{k:c[k] for k in ("occurrence_id","metric_original","metric_ko","context_original","time_original","comparator_original","result_status")}]
            accepted,_=decode_measurements(values,choices,rows)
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
                     **{k:c[k] for k in ("metric_original","metric_ko","context_original","time_original","comparator_original","result_status")}}
    return result
