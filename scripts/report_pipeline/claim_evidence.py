"""Claim-level evidence checks, with deterministic coverage and compact citation groups."""
from __future__ import annotations

import hashlib
import re
from collections import defaultdict

from .source_documents import GAP, normalized_text
from .source_evidence import EvidenceError
from .passage_index import ReviewResponseError, UnsupportedEvidenceError
from .quantity_match import quantities, supported_quantities, missing_quantities
from .source_fact_cards import verify_named_claim_scope
from .claim_context import ANAPHOR, reference_context

# Sentence punctuation followed by a space, avoiding decimal points.
SENTENCE = re.compile(r"(?<=[.!?。！？])\s+")
MEASURE = re.compile(r"(?<![\d.])(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?\s*(?:%|퍼센트|년|개월|일간|시간|분간|초간|명|마리|제곱마일|마일|square miles?\b|miles?\b|km\b|kg\b|mg\b|℃|°C|Hz\b)", re.I)
NUMBER = re.compile(r"\d+(?:\.\d+)?")
PERCENT = re.compile(r"(\d+(?:,\d{3})*(?:\.\d+)?)\s*(?:%|퍼센트|percent\b|per cent\b)", re.I)
KINDS = {"fact", "interpretation", "hypothesis", "nonclaim"}
ALL_KEYS = [f"source_{i}" for i in range(1, 7)]


def digest(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


USAGE_SECTION_IDS = ("01", "02", "03", "03-1", "03-2", "03-3", "03-4", "03-5", "04", "05", "06")


def source_usage_note(report, number):
    """Pure cross-reference, not a factual statement about an original.
    Use only code-owned section IDs and exact matching quotation URL.
    Whole review still verifies every declared field/source pair.
    """
    source = report["sources"][number - 1]
    key = f"source_{number}"
    fields = {s.get("id") for s in report.get("sections", [])
              if key in s.get("source_keys", [])}
    if fields - set(USAGE_SECTION_IDS):
        return ""
    labels = [f"{field}절" for field in USAGE_SECTION_IDS if field in fields]
    if source.get("url") and source["url"] == report.get("quotation", {}).get("source_url"):
        labels.append("인용·첨언")
    from .source_observation import is_observed_report,UNUSED_NOTE
    return "활용 위치: " + ", ".join(labels) if labels else UNUSED_NOTE if is_observed_report(report) else ""


def refresh_source_usage_notes(report):
    for number, source in enumerate(report.get("sources", []), 1):
        note = source_usage_note(report, number)
        if note:
            source["used_for"] = note
    return report


def editorial_label(report,group):
    """Exact code-owned neutral fallback names, never user/model factual text."""
    if group=="heading.05":
        return "최근 연구 및 동향"
    match=re.fullmatch(r"table\.table_([1-4])\.title",group)
    if not match:return ""
    num=match.group(1)
    table=next((t for t in report.get("tables",[]) if t.get("id")==f"table_{num}"),None)
    if table is None:return ""
    if num=="4":return "<표4> 더 읽을 거리"
    label={"01":"배경 정리","02":"개념 정리","03":"주요 내용 비교","04":"사례 정리",
           "05":"연구 동향 정리","06":"적용 관점 정리"}.get(str(table.get("placement_hint")),"주요 내용 정리")
    return f"<표{num}> {label}"


def collect_units(report: dict) -> list[dict]:
    """Enumerate actual text to prevent the reviewer silently skipping report passages."""
    from .source_observation import is_observed_report,case_omitted
    observation_keys=ALL_KEYS[:len(report.get("sources",[]))] if is_observed_report(report) else ALL_KEYS
    units = []
    def add(group, text, keys=None, *, split=True, context=""):
        if not isinstance(text, str) or not text.strip():
            return
        parts = SENTENCE.split(normalized_text(text)) if split else [normalized_text(text)]
        for index, part in enumerate(parts):
            if part:
                unit={"id": f"{group}.{index}", "group": group, "text": part,
                      "source_keys": list(keys if keys is not None else observation_keys), "context": context}
                from .status_cards import report_status
                date=report.get("date","")
                if isinstance(date,str) and re.fullmatch(r"\d{4}-\d{2}-\d{2}",date) and report_status(unit):
                    unit["report_as_of"]=date
                units.append(unit)
    add("title", report.get("title"), split=False)
    add("subtitle", report.get("subtitle"), split=False)
    abstract = report.get("abstract", "")
    for i, item in enumerate(abstract if isinstance(abstract, list) else [abstract]):
        add(f"abstract.{i}", item)
    add("summary_note", report.get("summary_note", {}).get("body"))
    for i, keyword in enumerate(report.get("keywords", [])):
        add(f"keyword.{i}", keyword, split=False)
    quote = report.get("quotation", {})
    quote_keys = [f"source_{i}" for i, source in enumerate(report.get("sources", []), 1)
                  if source.get("url") == quote.get("source_url")]
    # Review the bilingual paraphrase together, including attribution.
    add("quotation", " | ".join(str(quote.get(k) or "") for k in
                                ("quote", "korean_translation", "attribution", "source_title")),
        quote_keys, split=False)
    for section in report.get("sections", []):
        sid, keys = section["id"], section.get("source_keys", [])
        if case_omitted(report,section):
            add("heading.04",section["title"],[],split=False);units[-1]["editorial_label"]=True
            add("section.04.0",section["body"][0],[],split=False);units[-1]["editorial_label"]=True
            continue
        add(f"heading.{sid}", section.get("title"), keys, split=False)
        if sid=="05" and section.get("title")==editorial_label(report,"heading.05"):
            units[-1]["editorial_label"]=True
        previous_paragraphs=[]
        for i, paragraph in enumerate(section.get("body", [])):
            start=len(units)
            add(f"section.{sid}.{i}", paragraph, keys, context=section.get("title", ""))
            # Only an explicit referential phrase inherits the nearest
            # preceding sentence/paragraph, never facts from another section.
            preceding=[]
            for u in units[start:]:
                if ANAPHOR.search(u["text"]):
                    antecedent=" ".join([*previous_paragraphs[-2:],*preceding])
                    if antecedent:u["antecedent"]=antecedent
                preceding.append(u["text"])
            previous_paragraphs.append(paragraph)
    for i, item in enumerate(report.get("term_box", {}).get("items", [])):
        add(f"term.{i}", item.get("description"), context=item.get("term", ""))
    flow = report.get("flow_diagram", {})
    # Include the complete flow, so unsupported causal arrows are reviewed.
    add("flow", " → ".join(flow.get("steps", [])) + " | " + flow.get("caption", ""),
        split=False, context=flow.get("title", ""))
    for table in report.get("tables", []):
        tid = table["id"]
        add(f"table.{tid}.title", table.get("title"), split=False)
        label=editorial_label(report,f"table.{tid}.title")
        if label and table.get("title")==label:
            units[-1]["editorial_label"]=True
        for i, row in enumerate(table.get("rows", [])):
            from .reading_table import bound_reading_number
            n=bound_reading_number(row[1],report.get("sources",[])) if tid=="table_4" and len(row)==3 else None
            add(f"table.{tid}.{i}", " | ".join(str(x) for x in row), [f"source_{n}"] if n else None, split=False,
                context=table.get("title", "") + " | " + " | ".join(table.get("headers", [])))
        add(f"table.{tid}.caption", table.get("caption"), context=table.get("title", ""))
    for i, item in enumerate(report.get("section_notes", [])):
        add(f"note.{i}", " | ".join(str(item.get(k, "")) for k in ("body", "caption")), split=False)
    for i, item in enumerate(report.get("takeaways", [])):
        add(f"takeaway.{i}", item.get("body") if isinstance(item, dict) else item,
            context=item.get("title", "") if isinstance(item, dict) else "")
    for i, item in enumerate(report.get("further_reading", [])):
        matches=[n for n,s in enumerate(report.get("sources",[]),1) if item.get("title")==s.get("title") and item.get("author")==s.get("publisher")]
        add(f"reading.{i}", " | ".join(str(item.get(k, "")) for k in ("title", "author", "reason")), [f"source_{matches[0]}"] if len(matches)==1 else None,split=False)
    for i, source in enumerate(report.get("sources", []), 1):
        note = source_usage_note(report, i)
        exact_note = bool(note and source.get("used_for") == note)
        add(f"source.{i}", source.get("used_for"), [f"source_{i}"], split=not exact_note,
            context=source.get("title", ""))
        if exact_note:
            units[-1]["source_usage_reference"] = True
    return units


def canonical_number(value):
    # Only unambiguous decimal spelling equivalence: 12.0 == 12.
    # No unit conversion, rounding, or inferred percentage.
    value=value.replace(",","")
    integer,dot,fraction=value.partition(".")
    integer=integer.lstrip("0") or "0"
    fraction=fraction.rstrip("0")
    return integer+("."+fraction if fraction else "")


def number_literals(text):
    return {canonical_number(m.group()) for m in re.finditer(r"(?<![\d.])(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?(?![\d.])",text)}


def percentage_literals(text):
    return {canonical_number(x) for x in PERCENT.findall(text)}


def measurements(text: str) -> set[str]:
    return {canonical_number(NUMBER.search(m.group().replace(",", "")).group()) for m in MEASURE.finditer(text)}


def needs_anchor(unit: dict, kind: str) -> bool:
    # Allow non-factual headings, keywords, open questions and explicit report-plan text only.
    if kind == "nonclaim" and (unit.get("source_usage_reference") is True or unit.get("editorial_label") is True):
        return False
    group, text = unit["group"], unit["text"]
    structural = (group in {"title", "subtitle"} or group.startswith(("heading.", "keyword."))
                  or group.endswith(".title") or text.endswith(("?", "？"))
                  or text.startswith(("본 리포트", "이 리포트", "이 보고서", "본 보고서")))
    return kind != "nonclaim" or bool(measurements(text)) or not structural


def validate_claim_batch(units: list[dict], documents: list[dict], verdict: dict) -> list[dict]:
    by_id = {unit["id"]: unit for unit in units}
    by_key = dict(zip(ALL_KEYS, documents))
    if not isinstance(verdict, dict) or not isinstance(verdict.get("claims"), list):
        raise EvidenceError("주장 검증 응답 누락")
    audit = []
    seen = set()
    for check in verdict["claims"]:
        if not isinstance(check, dict) or check.get("id") not in by_id or check["id"] in seen:
            raise EvidenceError("주장 검증 ID 누락 또는 중복")
        uid = check["id"]
        unit = by_id[uid]
        kind, anchors = check.get("kind"), check.get("anchors")
        if kind not in KINDS or check.get("supported") is not True or check.get("issue") != "":
            raise UnsupportedEvidenceError(f"주장 {uid} 미검증: {str(check.get('issue', ''))[:300]}", code="claim_unsupported", field=uid)
        if not isinstance(anchors, list):
            raise EvidenceError(f"주장 {uid} 근거 누락")
        # Quantitative observations and named readings cannot be waived as nonclaims.
        nums = measurements(unit["text"])
        # Pure headings/questions may be nonclaims, but assertions should be classified as fact or interpretation.
        must_anchor = needs_anchor(unit, kind) or (unit["group"].startswith(("reading.", "source.", "quotation")) and not unit.get("source_usage_reference"))
        if must_anchor and not anchors:
            raise ReviewResponseError("claim_required_anchor_missing", uid)
        if nums and kind != "fact":
            raise ReviewResponseError("claim_numeric_classification", uid)
        refs = []
        found_nums = set()
        found_percents = set()
        exact_passages=[]
        named_passages=defaultdict(list)
        for link in anchors:
            if not isinstance(link, dict):
                raise EvidenceError("주장 근거 구조 오류")
            key = link.get("source_key")
            passage, assertion = normalized_text(str(link.get("passage", ""))), normalized_text(str(link.get("assertion", "")))
            if (key not in by_key or key not in unit["source_keys"] or not assertion
                    or assertion not in unit["text"] or len(passage) < 35 or len(passage) > 500
                    or GAP.strip() in passage or passage not in by_key[key]["document_text"]):
                raise EvidenceError(f"주장 {uid} 원문 또는 출처 연결 오류")
            exact_passages.append(passage)
            named_passages[key].append(passage)
            found_nums.update(number_literals(passage))
            found_nums.update(n for _,n in supported_quantities(passage))
            found_percents.update(percentage_literals(passage) | {n for u,n in supported_quantities(passage) if u=="percent"})
            ref = {"source_key": key, "passage_sha256": digest(passage), "assertion_sha256": digest(assertion)}
            if "passage_id" in link:
                ref.update({k: link[k] for k in ("passage_id", "start", "end")})
            refs.append(ref)
        if refs and (wrong:=verify_named_claim_scope(unit["text"],{ref["source_key"] for ref in refs},by_key,named_passages,antecedent=reference_context(unit))):
            raise UnsupportedEvidenceError(f"주장 {uid} 명시된 사례·대상이 연결 원문에서 확인되지 않음",
                                           code="claim_named_source_mismatch",field=uid,source_key=wrong)
        if nums - found_nums or percentage_literals(unit["text"]) - found_percents or missing_quantities(unit["text"],exact_passages):
            raise UnsupportedEvidenceError(f"주장 {uid} 수치 또는 비율이 연결된 원문에 없음", code="claim_numeric_mismatch", field=uid)
        seen.add(uid)
        audit.append({"id": uid, "text_sha256": digest(unit["text"]), "kind": kind, "anchors": refs})
    if seen != set(by_id):
        raise EvidenceError("검증되지 않은 주장 또는 문장 누락")
    return audit


def citation_groups(units: list[dict], audit: list[dict]) -> dict[str, list[int]]:
    groups = defaultdict(set)
    ids = {unit["id"]: unit["group"] for unit in units}
    for item in audit:
        for anchor in item["anchors"]:
            groups[ids[item["id"]]].add(int(anchor["source_key"].split("_")[1]))
    return {group: sorted(keys) for group, keys in groups.items()}


def verify_claim_coverage(report: dict, audit: list[dict]) -> None:
    units = collect_units(report)
    expected = {u["id"]: digest(u["text"]) for u in units}
    actual = {a["id"]: a["text_sha256"] for a in audit}
    if not expected or len(actual) != len(audit) or actual != expected:
        raise EvidenceError("발행 문서와 주장 검증 기록 불일치")
    if citation_groups(units, audit) != report.get("claim_citations"):
        raise EvidenceError("발행 문서 출처 표기와 검증 기록 불일치")
