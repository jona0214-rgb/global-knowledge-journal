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
EXPLICIT_SITE_HEADER=re.compile(r"구간|지역|지점|장소|대조군|비교군|서로\s*다른|site|reach",re.I)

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
    # Only explicit immediately preceding secondary-report attribution which
    # is tied to the chosen numeric clause; do not infer via distant text.
    metric=fixed["metric_original"]
    before=passage.text[:max(0,fixed["metric_start"]-passage.start)]
    if SECONDARY.search(before[-120:]+" "+metric[:100]) and not ATTRIBUTION.search(text):
        fail(unit,"claim_secondary_attribution_missing","원문이 다른 보고서를 인용한 수치임. 원 저자·재인용 범위와 조건을 보존")

def enforce_comparison_context(unit, passages):
    context=unit.get("context","")
    if not unit.get("group","").startswith("table.") or len(BARE_TIME_HEADER.findall(context))<2:return
    if EXPLICIT_SITE_HEADER.search(context):return
    # Reject only when the actual chosen evidence explicitly compares another
    # restored site and the header collapses sites into a bare time series.
    if any(DISTINCT_SITE.search(p.text) for p in passages):
        fail(unit,"claim_comparator_header_conflict","서로 다른 조사 구간을 같은 장소의 시간 변화처럼 표기. 실제 구간과 시점을 열 제목에 명시")

def scope_payload(unit, prior):
    return {"candidate_source_keys":list(unit["source_keys"]),
            "previously_selected_source_keys":sorted({a["source_key"] for a in prior.get("anchors",[])}),
            "antecedent_not_evidence":reference_context(unit)}
