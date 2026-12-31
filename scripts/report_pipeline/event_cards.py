"""Narrow original-only date/event routing.
Exact, affirmative clauses identify project phases; no model verdict or
claim truth is inferred. Unknown/conditional language stays with review.
"""
from __future__ import annotations
import re

YEAR=r"(?:19\d{2}|20\d{2}|2100)"
# Precise direct assertions only, not plans, expected dates, or later actions.
START=re.compile(r"\b(?:construction|restoration work|building work|installation)(?:\s+(?:for|of|on|at)\s+[^,;.!?]{2,110}?)?\s+(?:began|started|commenced)\s+(?:in|during)\s+(?P<year>"+YEAR+r")\b",re.I)
COMPLETE=re.compile(r"\b(?:construction|restoration work|building work|installation)(?:\s+(?:for|of|on|at)\s+[^,;.!?]{2,110}?)?\s+(?:was|were)\s+completed\s+(?:in|during)\s+(?P<year>"+YEAR+r")\b",re.I)
AUTHORIZE=re.compile(r"\b(?:project|program|programme)\s+(?:was|were)\s+(?:authorized|authorised|approved)(?:\s+by\s+[^,;.!?]{1,55}?)?\s+in\s+(?:the\s+)?(?P<year>"+YEAR+r")\b",re.I)
UNCERTAIN=re.compile(r"\b(?:not|never|planned|proposed|scheduled|expected|estimated|predicted|may|might|could|would|should|if)\b",re.I)
LENGTH_OBJECT=re.compile(r"\b(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?\s+(?:square\s+)?miles?\s+of\s+(?:the\s+|a\s+|an\s+)?[A-Za-z][A-Za-z -]{3,100}",re.I)
PHASES=(("construction_start",START),("construction_complete",COMPLETE),("authorization",AUTHORIZE))

def explicit_event_role(text,year):
    """Identify a past event only when one exact affirmative role is linked
    to that literal year within the same clause."""
    if UNCERTAIN.search(text):return ""
    matches={role for role,pattern in PHASES for m in pattern.finditer(text) if m["year"]==str(year)}
    return next(iter(matches)) if len(matches)==1 else ""

def has_length_object(text):
    return bool(LENGTH_OBJECT.search(text))

def supplemental_spans(text):
    """Find bounded event clauses that can straddle word windows. Original
    text only; return exact offsets, never concatenate across extraction gaps.
    The caller decides whether an extra window is needed.
    """
    # Split on clause/paragraph delimiters, but never decimal comma/point.
    cuts=[0]
    for m in re.finditer(r"[,;.!?。！？\n|]",text):
        i=m.start()
        if m.group() in ",." and i and i+1<len(text) and text[i-1].isdigit() and text[i+1].isdigit():continue
        cuts.extend((i,i+1))
    cuts.append(len(text))
    for lo,hi in zip(cuts,cuts[1:]):
        if hi-lo<12 or hi-lo>240:continue
        clause=text[lo:hi]
        if not any(explicit_event_role(clause,m["year"]) for _,pat in PHASES for m in pat.finditer(clause)):continue
        if "..." in clause:continue
        while lo<hi and text[lo].isspace():lo+=1
        while hi>lo and text[hi-1].isspace():hi-=1
        if hi-lo>=45:yield lo,hi


# Keep source qualification and recovery's original index/fingerprint
# unchanged. The additional windows belong solely to report writing/review.
from .passage_index import PassageIndex,Passage,MIN_PASSAGE,MAX_PASSAGE,sha
from .source_documents import GAP

class ReportPassageIndex(PassageIndex):
    """Same immutable original slices plus uncovered exact event clauses.
    Source qualification continues to use the unmodified base index."""
    def __init__(self,documents):
        super().__init__(documents)
        for key,doc in self.documents.items():
            text=doc["document_text"];passages=self.by_source[key]
            for lo,hi in supplemental_spans(text):
                if any(p.start<=lo and hi<=p.end for p in passages):continue
                snippet=text[lo:hi]
                if GAP.strip() in snippet or not MIN_PASSAGE<=len(snippet)<=MAX_PASSAGE:continue
                h=sha(snippet);pid=f"{key}.{lo}.{h[:10]}"
                passage=Passage(pid,key,lo,hi,snippet,h)
                self.by_id[pid]=passage;passages.append(passage)
            passages.sort(key=lambda p:(p.start,p.end))
