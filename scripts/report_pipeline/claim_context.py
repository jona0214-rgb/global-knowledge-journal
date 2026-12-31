"""Precision-first source-bound editorial checks. Rules reject explicit
contradictions, never approve a claim. The independent semantic review remains
responsible for claims that these narrow detectors cannot adjudicate."""
from __future__ import annotations
import re
from .passage_index import UnsupportedEvidenceError

ANAPHOR=re.compile(r"^\s*(?:이|해당|앞서\s*언급한)\s*(?:복원\s*)?(?:사업|프로젝트|연구|사례|조사|실험|구간)(?:은|는|이|가|의|에서|으로|\s)")
def reference_context(unit):
    """Only explicit anaphora may inherit the immediately preceding reader
    context. It is not evidence and is never joined to original passages."""
    return unit.get("antecedent","") if ANAPHOR.search(unit["text"]) else ""

# Curated, deliberately non-exhaustive contrasts, not translations inferred
# from model labels. Exact source metric clause is required. Avoid matching
# coordinated/negated claims or treating a neighboring value as proof.
CONTRASTS=(
    (r"\bactive riparian area\b",
     r"습지\s*식생\s*면적|식생\s*(?:지역|면적)|활동적\s*식생\s*지역|식생\s*(?:종\s*)?다양성|홍수\s*조절\s*(?:능력|기능)|조림\s*면적",
     r"하천변|수변|riparian"),
)
SECONDARY=re.compile(r"(?:미국의\s*한\s*보고서에\s*의하면|according to (?:an?|one) (?:\w+ )?report)",re.I)
ATTRIBUTION=re.compile(r"재인용|인용|(?:한|다른|별도)\s*보고서|보고서를\s*(?:소개|근거)|출처가\s*소개")
DISTINCT_SITE=re.compile(r"(?:comparisons? with (?:a|another|the) (?:reach|site|area) restored|(?:different|separate|another) (?:site|reach|location).*?restor)",re.I)
BARE_TIME_HEADER=re.compile(r"복원\s*후\s*[（(]?\s*\d+\s*년")
DISTINCT_TITLE=re.compile(r"서로\s*다른|다른\s*(?:구간|지역|지점|장소)|별개|별도|각각의|상이한|distinct|separate|different",re.I)
SAME_TITLE=re.compile(r"같은\s*(?:장소|구간|지역|지점)|동일\s*(?:장소|구간|지역|지점)|한\s*(?:장소|구간|지역|지점)|same\s+(?:site|reach|location)|single\s+(?:site|reach|location)",re.I)
GROUP_LABEL=re.compile(r"구간|지역|지점|장소|대조군|비교군|site|reach",re.I)
TIME_LABEL=re.compile(r"(?:복원\s*(?:후|경과)?\s*)?[(（]?\s*\d+\s*년\s*(?:후|경과|차|째)?\s*[)）]?")
SAME_SOURCE_DESIGN=re.compile(r"(?:same|single) (?:site|reach|location).{0,120}(?:follow.up|longitudinal|tracked|monitored)|(?:follow.up|longitudinal|tracked|monitored).{0,120}(?:same|single) (?:site|reach|location)",re.I)

def fail(unit, code, detail):
    raise UnsupportedEvidenceError(detail,code=code,field=unit["id"])

def enforce_measurement_context(unit, proof, fixed, occurrence, passage):
    """Exact selected source measurement owns the meaning. This handles known
    high-signal confusions; unknown language goes to independent review."""
    from .measurement_cards import clause_bounds
    text=unit["text"]
    lo,hi=clause_bounds(text,occurrence["start"],occurrence["end"])
    claim=text[lo:hi]
    if unit.get("group","").startswith("table."):
        # Row label is the metric when cells contain only values.
        claim=text.split("|",1)[0]+" "+claim
    for original,wrong,correct in CONTRASTS:
        if (re.search(original,fixed["metric_original"],re.I) and re.search(wrong,claim)
                and not re.search(correct,claim,re.I) and not re.search(r"아니|않|구분|별개|대신",claim)):
            fail(unit,"claim_metric_label_conflict","측정 대상이 원문 수치의 대상과 다름. 수치와 대상 명칭을 함께 수정")
    # Explicit past construction phase and initial action belong together.
    # Never infer a starting method from an adjacent later project action.
    from .event_cards import explicit_event_role
    role=explicit_event_role(fixed["metric_original"],occurrence["value"]) if occurrence["kind"]=="calendar_year" else ""
    if role:
        phase_patterns={"construction_start":r"착공|(?:공사|시공|건설)[^,;.!?]{0,65}?(?:시작|착수)",
                        "construction_complete":r"완공|(?:공사|시공|건설)[^,;.!?]{0,65}?(?:완료|마무리)",
                        "authorization":r"승인|인가|허가"}
        found={k for k,v in phase_patterns.items() if re.search(v,claim)}
        if len(found)==1 and role not in found and not re.search(r"아니|않|이후|이전|전후",claim):
            fail(unit,"claim_event_phase_conflict","연도와 연결된 원문 사건 단계(승인·착공·완료)가 다름")
        if (role=="construction_start" and re.search(r"\b(?:began|started|commenced)\s+(?:in|during)\s+\d{4}\s+(?:with|by)\s+backfill",fixed["metric_original"],re.I)
            and re.search(r"제방\s*철거(?:를\s*시작으로|로\s*(?:공사|시공|착공)|부터\s*(?:시작|착수))",claim)
            and not re.search(r"되메우|메우|백필|아니|않|이후",claim)):
            fail(unit,"claim_event_method_conflict","착공 연도의 실제 첫 작업은 운하 되메우기이며 다른 관련 공사로 대체할 수 없음")
    # Only explicit immediately preceding secondary-report attribution which
    # is tied to the chosen numeric clause; do not infer via distant text.
    metric=fixed["metric_original"]
    before=passage.text[:max(0,fixed["metric_start"]-passage.start)]
    if SECONDARY.search(before[-120:]+" "+metric[:100]) and not ATTRIBUTION.search(text):
        fail(unit,"claim_secondary_attribution_missing","원문이 다른 보고서를 인용한 수치임. 원 저자·재인용 범위와 조건을 보존")

def _table_parts(unit):
    group=unit.get("group","")
    if not group.startswith("table.") or not group.rsplit(".",1)[-1].isdigit():return "",[]
    parts=[x.strip() for x in unit.get("context","").split("|")]
    return parts[0],parts[1:] if len(parts)>1 else []

def _years(text):
    from .quantity_match import quantity_occurrences
    return {o["value"] for o in quantity_occurrences(text) if o["kind"]=="year"}

def _time_columns(unit):
    title,headers=_table_parts(unit)
    return title,[(h,_years(h)) for h in headers if _years(h)]

def _explicit_comparison_labels(title,columns):
    # A word like '구간' in a title is not a group identifier; '한 구간'
    # explicitly conflicts with independent comparison sites. Require
    # distinct header labels, or clear distinct-group title + duration labels.
    if SAME_TITLE.search(title):return False
    labels=[]
    for header,_ in columns:
        label=TIME_LABEL.sub("",header)
        label=re.sub(r"복원|경과|비교|구간|지역|지점|장소|후|[()（）\s,·:/-]","",label)
        labels.append(label.casefold())
    if all(len(x)>=2 for x in labels) and len(set(labels))==len(labels):return True
    if DISTINCT_TITLE.search(title) and all(GROUP_LABEL.search(h) for h,_ in columns):return True
    return False

def comparison_design_passages(index,unit,keys=None):
    """Original-only distinct-site evidence, including passages the model
    did not cite. Require both report durations locally in the same source
    and an explicit differently restored comparison-site clause. Do not
    make a deterministic finding if the same context explicitly documents
    a same-site longitudinal design. A cue is not factual approval.
    """
    from .source_documents import GAP
    title,columns=_time_columns(unit)
    periods=set().union(*(y for _,y in columns)) if columns else set()
    if len(columns)<2 or len(periods)<2:return []
    keys=set(keys if keys is not None else unit.get("source_keys",[]))
    hits=[]
    for k in sorted(keys):
        raw=index.documents[k]["document_text"]
        # Candidate original spans must be real indexed, complete snippets.
        for p in index.by_source[k]:
            for m in DISTINCT_SITE.finditer(p.text):
                lo=p.start+m.start();hi=p.start+m.end()
                # No extraction-gap joins. Local context captures the
                # comparison's study period, not an unrelated study elsewhere.
                left=max(0,lo-650);right=min(len(raw),hi+650)
                pre=raw[left:lo];post=raw[hi:right]
                if GAP.strip() in pre:left+=pre.rfind(GAP.strip())+len(GAP.strip())
                if GAP.strip() in post:right=hi+post.find(GAP.strip())
                context=raw[left:right]
                explicit_years=_years(raw[lo:min(right,hi+100)])
                if not (periods<=_years(context) and explicit_years&periods):continue
                if SAME_SOURCE_DESIGN.search(context):continue
                hits.append(p)
                break
            if hits and hits[-1].source_key==k:break
    return hits

def enforce_comparison_context(unit,passages,index=None):
    title,columns=_time_columns(unit)
    if len(columns)<2 or len(set().union(*(y for _,y in columns)))<2:return
    if _explicit_comparison_labels(title,columns):return
    # Check selected originals independently of the model's anchor choices.
    # A different candidate source cannot veto a genuinely supported claim.
    selected={p.source_key for p in passages}
    design=comparison_design_passages(index,unit,selected) if index is not None else []
    if design or (index is None and any(DISTINCT_SITE.search(p.text) for p in passages)):
        fail(unit,"claim_comparator_header_conflict","서로 다른 조사 구간을 같은 장소의 시간 변화처럼 표기. 실제 구간과 시점을 열 제목에 명시")

def scope_payload(unit, prior):
    return {"candidate_source_keys":list(unit["source_keys"]),
            "previously_selected_source_keys":sorted({a["source_key"] for a in prior.get("anchors",[])}),
            "antecedent_not_evidence":reference_context(unit)}
