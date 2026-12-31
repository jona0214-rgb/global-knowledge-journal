"""Reader-first editorial planning and original-only comparison routing.

Similarity and context cues are advisory, not factual verdicts. Exact evidence,
source roles, citations and independent final review remain mandatory.
"""
from __future__ import annotations

from collections import defaultdict
from functools import lru_cache
from difflib import SequenceMatcher
import re
import unicodedata

from .quantity_match import quantity_occurrences

READER_POLICY = (
    "Write for an interested non-specialist adult, not for the source evaluator. "
    "Understand the original, select its useful facts, reconstruct them in your own coherent Korean prose, and verify the reconstructed meaning. "
    "Do not copy a source outline, inventory, audit note, or a detached translation. Explain unfamiliar essential concepts at FIRST meaningful use: what it is, why it matters in this topic, and how it connects to the following explanation or case. Korean term (exact original) alone is not an explanation. "
    "Prefer clear Korean clauses and accepted Korean terms and verified native names; avoid mechanical translation connectors, unnecessary English, literal loanwords where an accepted Korean equivalent exists, and accidental duplicated words. A table title/column must be independently understandable. Explain a necessary method or index in plain language before mentioning its formal name. "
    "Build 01 background/question, 02 concepts, 03 mechanism and evidence, 04 actual case with setting/problem/approach/observed results/limits, 05 present state with dates, 06 implications and unresolved questions. "
    "Each paragraph adds a distinct idea and has a reason to follow the preceding one. Check individual topic sentences against the previous paragraph; adding many words does not make a repeated opening useful. Use a short transition only when it advances the argument. Explain a cause or mechanism before its consequences. Summarize or compare complicated findings instead of copying lists. A table, diagram or takeaway answers a distinct reader question, not a repetition of prose or a table of contents. "
    "Do not fill length with generic statements or repeated metrics. Explain the aim and affected setting before the case chronology. The glossary gives a brief one- or two-sentence definition; put detailed mechanisms in the body rather than repeating them. A concise supported explanation is better than padding. Keep essential scientific conditions, distinctions, units and uncertainty. "
    "Document gaps are private audit diagnostics. In prose state only a meaningful, evidence-supported limitation (e.g. an outcome was not measured), not which packet or passages the AI could not verify. Never display internal IDs."
)
CASE_CONTEXT_POLICY = (
    "For each named case keep the site or study group, intervention, dates, observation window, measured metric, reference/comparator, and result status together. "
    "Distinguish a restoration target state from the method used to reach it; distinguish baseline, restored, transitional and control/comparison sites. "
    "A comparison between distinct sites at different times is NOT a longitudinal follow-up of one site. In text and table column headings identify the actual site/group and observation period, rather than implying the same site was tracked, or omitting the comparator. "
    "If original evidence supports dates but not the same method or scope for both cases, clarify the scope instead of declaring the dates false. Verify dates, site names and methods from the same original and relevant methods/results sections; do not merge observations. "
    "When the supplied indexed extract is incomplete, say missing_evidence rather than claiming the entire original makes no such assertion. Never approve on date matches alone."
)
READER_ROLES = {
    "01": "배경과 독자가 풀 질문", "02": "핵심 개념 정의와 작동 방식",
    "03": "핵심 질문과 판단 기준", "03-1": "역사적 배경과 구체적 근거",
    "03-2": "구조·원인과 작동 원리", "03-3": "생활·사회적 영향",
    "03-4": "무엇을 어떻게 측정·평가하는가", "03-5": "현재 쟁점과 알려진 한계",
    "04": "사례 배경·목표/방법·비교 및 관측·의의와 한계",
    "05": "검증된 현재 상황과 비교", "06": "구체적인 의미와 남는 질문"
}
DEEP_ROLES = ("원인과 과정", "근거와 비교", "적용 범위와 한계")
CASE_ROLES = ("사례의 배경과 목표", "방법 및 조사 설계", "관측 결과", "비교·해석 및 한계", "사례의 의미")
COMPARE = re.compile(r"\b(?:compar\w*|control|baseline|study (?:sites?|reaches|groups?)|sampling|transects?|restor\w*|observ\w*|intervention|treatment|follow-up|longitudinal|cross-sectional)\b|비교|대조|대상|관측|조사|복원|전후|구간|기간|추적|기준", re.I)
CONTEXT = re.compile(r"\b(?:methodology|methods?|study (?:sites?|reaches|groups?)|control|baseline|compar\w*|transitional|unrestored|follow-up|longitudinal|restoration target)\b|연구방법|연구 방법|비교|대조|미복원|조사대상|추적|복원 목표", re.I)
YEAR = re.compile(r"(?<!\d)(?:18|19|20)\d{2}(?!\d)")
TEMPORAL = {"year","calendar_year","month","day","hour","minute","second"}

def _grams(value):
    value=re.sub(r"[^\w]", "", unicodedata.normalize("NFKC",value).casefold())
    return set(zip(value,value[1:]))

def duplicate_pairs(report, threshold=.33):
    """Flag within-section candidate overlap, not an automatic semantic error.
    Keep definitions and terms that must recur across separate sections."""
    rows=[]
    for s in report.get("sections",[]):
        if not isinstance(s,dict) or not str(s.get("id","")).startswith("03-"):continue
        body=s.get("body",[])
        for i,p in enumerate(body):
            if not isinstance(p,str) or len(p)<80:continue
            a=_grams(p)
            for j,q in enumerate(body[:i]):
                if not isinstance(q,str) or len(q)<80:continue
                b=_grams(q)
                if min(len(a),len(b))<30:continue
                score=len(a&b)/min(len(a),len(b))
                if score>=threshold:
                    rows.append({"field":f"section.{s['id']}.{i}","previous":f"section.{s['id']}.{j}","overlap":round(score,3)})
    return rows

def _sentences(text):
    return [x.strip() for x in re.split(r"(?<=[.!?。！？])\s+",text) if len(re.sub(r"[^\w]","",x))>=24]

def _clean(text):
    return re.sub(r"[^\w]","",unicodedata.normalize("NFKC",text).casefold())

def sentence_overlap_candidates(report):
    """Advisory opening/sentence-level comparison. Paragraph padding cannot
    mask a substantially repeated opening. Lexical similarity is not a
    semantic verdict; preserve meaningful recaps, names, and necessary terms.
    """
    out=[]
    for s in report.get("sections",[]):
        if not isinstance(s,dict) or not str(s.get("id","")).startswith("03-"):continue
        body=s.get("body",[])
        for i in range(1,len(body)):
            if not isinstance(body[i],str) or not isinstance(body[i-1],str):continue
            previous=_sentences(body[i-1]);following=_sentences(body[i])
            if not previous or not following:continue
            best=None
            for ai,a in enumerate(previous):
                for bi,b in enumerate(following):
                    g,h=_grams(a),_grams(b)
                    if min(len(g),len(h))<18:continue
                    coverage=len(g&h)/min(len(g),len(h))
                    ratio=SequenceMatcher(None,_clean(a),_clean(b),autojunk=False).ratio()
                    # A joint threshold for the opening catches close
                    # paraphrases in the actual trial; stronger thresholds
                    # elsewhere avoid penalizing common technical vocabulary.
                    hit=(bi==0 and coverage>=.30 and ratio>=.50) or (coverage>=.68 and ratio>=.63)
                    if hit and (best is None or coverage+ratio>best[0]):
                        best=(coverage+ratio,ai,bi,coverage,ratio)
            if best:
                _,a,b,coverage,ratio=best
                out.append({"field":f"section.{s['id']}.{i}","previous":f"section.{s['id']}.{i-1}","previous_sentence":a,"sentence":b,"coverage":round(coverage,3),"sequence":round(ratio,3)})
    return out

# Do not mechanically replace ambiguous technical wording. Flag a small
# high-signal pattern set for an already budget-bounded advisory edit.
TRANSLATION_CUE=re.compile(r"왜냐하면,|밸리\s*플로어|자연(?:적)?\s*공정\s*회복|습지고\s*기능")
DOUBLED_WORD=re.compile(r"(?<![가-힣])([가-힣]{2,12})\s+\1(?![가-힣])")
def language_candidates(report):
    out=[]
    def check(field,text):
        if not isinstance(text,str):return
        from .editorial_quality import BAD_READER_FRAGMENT
        if TRANSLATION_CUE.search(text) or DOUBLED_WORD.search(text) or BAD_READER_FRAGMENT.search(text):
            out.append({"field":field,"code":"reader_language_advisory"})
    for s in report.get("sections",[]):
        for i,body in enumerate(s.get("body",[])):check(f"section.{s.get('id')}.{i}",body)
    for i,item in enumerate(report.get("term_box",{}).get("items",[])):
        check(f"term.{i}",item.get("description"))
    flow=report.get("flow_diagram",{})
    for text in [*flow.get("steps",[]),flow.get("caption","")]:check("flow",text)
    for i,item in enumerate(report.get("section_notes",[])):check(f"note.{i}",item.get("body"))
    from .editorial_quality import BAD_READER_FRAGMENT
    for t in report.get("tables",[]):
        for i,row in enumerate(t.get("rows",[])):
            if any(BAD_READER_FRAGMENT.search(v) for v in row if isinstance(v,str)):
                out.append({"field":f"table.{t.get('id')}.{i}","code":"reader_language_advisory"})
    for t in report.get("tables",[]):
        for i,h in enumerate(t.get("headers",[])):check(f"table.{t.get('id')}.header.{i}",h)
    for i,item in enumerate(report.get("takeaways",[])):
        check(f"takeaway.{i}",item.get("body") if isinstance(item,dict) else item)
    return out

DEFINITION_CUE=re.compile(r"뜻(?:한다|이다)|의미(?:한다|이다)|이라(?:는|고)|란\s|정의|목표\s*상태|가리킨다|지칭한다|말한다|작동하는\s*원리|상태를\s*말|목표로\s*한다")

def concept_intro_candidates(report):
    """Flag a missing obvious definition cue at first body mention of a
    glossary concept. Advisory: an implicit explanation may already suffice."""
    out=[]
    for i,item in enumerate(report.get("term_box",{}).get("items",[])):
        label=item.get("term","")
        if not isinstance(label,str) or not re.search(r"\([^()]+\)",label):continue
        name=re.sub(r"\([^()]*\)","",label).strip()
        if len(name)<3:continue
        # A glossary label with a parenthetical English original is eligible.
        # A shorter literal name before a terminal role noun may appear.
        aliases=[name]
        if name.endswith(" 복원"):aliases.append(name[:-3].strip())
        found=False
        for sec in report.get("sections",[]):
            for j,body in enumerate(sec.get("body",[])):
                if not isinstance(body,str) or not any(a in body for a in aliases):continue
                if not DEFINITION_CUE.search(body):
                    out.append({"field":f"section.{sec['id']}.{j}","glossary_field":f"term.{i}","term":name})
                found=True;break
            if found:break
    from .korean_terms import configured_terms
    for item in configured_terms():
        if not item.get("explain"):continue
        term=item["ko"];aliases=[term,item["original"],*item.get("aliases",[])]
        for sec in report.get("sections",[]):
            is_02=sec.get("id")=="02"
            found=False
            for j,body in enumerate(sec.get("body",[])):
                if isinstance(body,str) and any(a.casefold() in body.casefold() for a in aliases):
                    if not DEFINITION_CUE.search(body) and not any(r["term"]==term for r in out):
                        out.append({"field":f"section.{sec['id']}.{j}","glossary_field":"configured_concept","term":term})
                    found=True;break
            if found:break
            if is_02:
                flow=report.get("flow_diagram",{})
                diagram=" ".join([*flow.get("steps",[]),flow.get("caption","")])
                if any(a.casefold() in diagram.casefold() for a in aliases):
                    if not DEFINITION_CUE.search(diagram) and not any(r["term"]==term for r in out):
                        out.append({"field":"flow","glossary_field":"configured_concept","term":term})
                    break
    return out

def reader_diagnostics(report):
    return {"candidate_duplicate_pairs":duplicate_pairs(report),"candidate_sentence_pairs":sentence_overlap_candidates(report),"concept_intro_candidates":concept_intro_candidates(report),"language_candidates":language_candidates(report),
            "paragraphs":sum(len(s.get("body",[])) for s in report.get("sections",[]) if isinstance(s,dict)),
            "advisory_not_fact_verdict":True}

def paragraph_context(report, group):
    """Read-only neighboring prose is context, never factual evidence."""
    m=re.fullmatch(r"section\.(0[1-6](?:-\d)?)\.(\d+)",group)
    if not m:
        term=re.fullmatch(r"term\.(\d+)(?:\.label)?",group)
        if term:
            items=report.get("term_box",{}).get("items",[])
            if int(term[1])<len(items):
                return {"paragraph_role":"1~2문장의 정의와 역할; 상세 방법은 본문에서 설명","term_label":items[int(term[1])].get("term"),"neighboring_draft_is_not_evidence":True}
        table=re.fullmatch(r"table\.(table_[1-4])\.(?:title|caption|header\.\d+|\d+)",group)
        if table:
            t=next((x for x in report.get("tables",[]) if x.get("id")==table[1]),None)
            if t:
                return {"paragraph_role":"독자용 비교표; 각 구간·기간·기준을 실제 원문과 연결하고 독립적으로 이해되게 표시","table_title":t.get("title"),"table_headers":t.get("headers"),"neighboring_draft_is_not_evidence":True}
        return None
    sections=report.get("sections",[]); sid=m[1]; i=int(m[2])
    section=next((x for x in sections if x.get("id")==sid),None)
    if not section or i>=len(section.get("body",[])):return None
    body=section["body"]
    role=(("근거와 비교 및 적용 범위·한계" if len(body)==2 and i==1 else DEEP_ROLES[i]) if sid.startswith("03-") and i<len(DEEP_ROLES) else
          CASE_ROLES[i] if sid=="04" and i<len(CASE_ROLES) else READER_ROLES.get(sid,""))
    return {"section_role":READER_ROLES.get(sid,""),"paragraph_role":role,
            "previous_paragraph":body[i-1] if i else None,
            "next_paragraph":body[i+1] if i+1<len(body) else None,
            "neighboring_draft_is_not_evidence":True}

@lru_cache(maxsize=4096)
def _date_keys(text):
    return {(o["kind"],o["value"]) for o in quantity_occurrences(text,include_bare_dates=True) if o["kind"] in TEMPORAL} | {
        ("calendar_year",v) for v in YEAR.findall(text)}

def _context_candidates(index, units, *, per_source=4):
    """Rank exact retained original passages, not model-generated statements.
    Date hits alone never establish the named event, metric or comparison."""
    out={}
    for u in units:
        text=u.get("text","")+" "+u.get("context",""); dates=_date_keys(text)
        if not (dates or COMPARE.search(text) or u.get("group","").startswith("section.04.")):continue
        by={}
        for key in u.get("source_keys",[]):
            scored=[]
            for p in index.by_source.get(key,[]):
                hits=dates&_date_keys(p.text)
                cue=bool(CONTEXT.search(p.text))
                if hits or cue:
                    score=4*len(hits)+2*cue+int(bool(COMPARE.search(p.text)))
                    scored.append((score,p.start,p.id,hits,cue))
            if scored:
                from .claim_context import comparison_design_passages
                design=[p.id for p in comparison_design_passages(index,u,{key})]
                scored.sort(key=lambda row:(-row[0],row[1]))
                chosen=list(dict.fromkeys(design))[:per_source]
                # Keep distinct date/duration routes instead of flooding the
                # packet with several windows for only the first matched year.
                for date in sorted(dates):
                    hit=next((r for r in scored if date in r[3]),None)
                    if hit and hit[2] not in chosen and len(chosen)<per_source:chosen.append(hit[2])
                context_hit=next((r for r in scored if r[4] and r[2] not in chosen),None)
                if context_hit and len(chosen)<per_source:chosen.append(context_hit[2])
                for row in scored:
                    if len(chosen)>=per_source:break
                    if row[2] not in chosen:chosen.append(row[2])
                by[key]=chosen
        if by:out[u["id"]]=by
    return out

def comparison_passage_ids(index,units):
    wanted=defaultdict(set)
    for by in _context_candidates(index,units).values():
        for key,ids in by.items():wanted[key].update(ids)
    return wanted

def comparison_payload(choices,units):
    candidates=_context_candidates(choices.index,units)
    lookup={pid:alias for alias,(_,pid) in choices.lookup.items()}
    return {uid:{k:[lookup[pid] for pid in ids if pid in lookup] for k,ids in by.items()}
            for uid,by in candidates.items()}

def writer_case_context_ids(index,plan):
    # The selected direct case anchors determine scope, never broaden it.
    row=plan.get("fields",{}).get("04",{})
    keys=sorted({a["source_key"] for a in row.get("anchors",[])})
    u={"id":"case_context","group":"section.04.0","text":row.get("focus",""),"context":"study reaches comparison","source_keys":keys}
    return comparison_passage_ids(index,[u])
