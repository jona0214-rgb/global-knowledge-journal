"""Visible prose gate, independent of factual evidence approval.
Do not translate cited titles, identifiers, foreign original quotations or
scientific symbols. Enforce readable Korean prose in Korean reports."""
from __future__ import annotations
import json
import os
import re
from .passage_index import UnsupportedEvidenceError,ReviewResponseError

KOREAN_PROSE_POLICY=(
    "All reader-facing prose, including corrections, paragraphs, analysis, descriptions, captions, and explanatory table cells "
    "MUST be fluent Korean. Original language quotation and exact bibliographic title, author, scientific name and necessary "
    "technical term may retain the original spelling. Never return an entire English paragraph or explanatory sentence. "
    "Internal aliases p1, p2, source_1, passage_ids and group IDs are wire-only; never include them in visible strings or table cells. "
    "The code renders verified numeric citations. Do not create a separate evidence-ID column."
)

ALIAS_LIST=re.compile(r"^\s*p\d{1,4}(?:\s*[,，;/]\s*p\d{1,4})*\s*$")
INTERNAL_MARK=re.compile(r"(?<![\w])(?:source_\d+|passage_ids?|additional_ref_[123]|source_fact_cards|section\.0\d(?:-\d)?\.\d+)(?![\w])",re.I)
CONTEXT_ALIAS=re.compile(r"(?:근거\s*(?:ID|아이디)?|passage\s*ID|evidence\s*ID)\s*[:：]?\s*p\d{1,4}(?:\s*[,，]\s*p\d{1,4})*",re.I)
EVIDENCE_HEADERS={"근거","근거id","근거번호","원문근거","출처","출처id","출처번호","evidence","evidenceid","passageid","passageids","sourcekeys","references"}
MULTI_ALIAS=re.compile(r"(?<![\w])p\d{1,4}(?:\s*[,，;/]\s*p\d{1,4})+(?![\w])")
ALIAS_PROSE=re.compile(r"(?<![\w])p\d{1,4}\s*(?:에 따르면|에 제시|에서 확인|을 참조|를 참조)")

def ko_enabled():
    return os.getenv("REPORT_LANGUAGE","ko").strip().casefold().startswith("ko")

def english_prose(text):
    if not isinstance(text,str) or not ko_enabled():return False
    # URLs and literal citations are not prose. Short names, acronyms and
    # scientific formulae remain permissible.
    t=re.sub(r"https?://\S+"," ",text)
    han=len(re.findall(r"[가-힣]",t))
    latin=len(re.findall(r"[A-Za-z]",t))
    words=re.findall(r"\b[A-Za-z]{2,}\b",t)
    kana=len(re.findall(r"[ぁ-ゟ゠-ヿ]",t));cjk=len(re.findall(r"[一-龯]",t))
    return (latin>=38 and len(words)>=8 and han/(han+latin or 1)<0.16) or (kana>=20 and han/(han+kana or 1)<0.16) or (cjk>=32 and han/(han+cjk or 1)<0.12)

def alias_only(text):
    return isinstance(text,str) and bool(ALIAS_LIST.fullmatch(text))

def visible_internal(text,*,alias_cell=False):
    return isinstance(text,str) and (bool(INTERNAL_MARK.search(text) or CONTEXT_ALIAS.search(text) or MULTI_ALIAS.search(text) or ALIAS_PROSE.search(text)) or
                                      (alias_cell and alias_only(text)))

def normalized_header(s):
    return re.sub(r"[^가-힣a-z0-9]","",str(s).casefold())

def strip_redundant_alias_columns(report):
    """Remove ONLY a fully redundant, pure-alias evidence column before audit.
    Never strip a legitimate measured value or bibliographic field."""
    removed=[]
    for t in report.get("tables",[]):
        if t.get("id")=="table_4":continue
        headers=t.get("headers",[]);rows=t.get("rows",[])
        if not isinstance(headers,list) or not rows or not all(isinstance(r,list) and len(r)==len(headers) for r in rows):continue
        cols=[i for i,h in enumerate(headers) if normalized_header(h) in EVIDENCE_HEADERS and
              all(alias_only(r[i]) for r in rows)]
        if not cols or len(headers)-len(cols)<2:continue
        for i in sorted(cols,reverse=True):
            headers.pop(i)
            for row in rows:row.pop(i)
        removed.append({"table":t.get("id"),"columns":len(cols),"alias_cells":len(cols)*len(rows)})
    if removed:
        report.pop("_claim_audit",None);report.pop("claim_citations",None);report.pop("_quality_audit",None)
        print("Removed visible redundant evidence alias columns: "+json.dumps(removed))
    return removed


def slot_text_issues(group,text,context=""):
    texts=text if isinstance(text,list) else [text]
    # Table 4's official reading titles and author names are original language.
    reading=group.startswith("table.table_4.")
    result=set()
    evidence_header=any(normalized_header(x) in EVIDENCE_HEADERS for x in context.split("|"))
    for i,value in enumerate(texts):
        if visible_internal(value,alias_cell=evidence_header or (alias_only(value) and bool(re.search(r"[,，;/]",value)))):
            result.add("visible_internal_evidence_id")
        if reading and isinstance(text,list) and i==1:continue
        if english_prose(value) or (isinstance(value,str) and any(english_prose(s) for s in re.split(r"(?<=[.!?。！？])\s+",value))):
            result.add("report_language_mismatch")
    return sorted(result)


def editorial_issues(report):
    # Use code-owned groups that the existing local repair engine can address.
    from .claim_evidence import collect_units
    groups={}
    for u in collect_units(report):
        groups.setdefault(u["group"],[]).append(u)
    out={}
    skip=("source.","reading.","keyword.")
    for group,units in groups.items():
        if group=="quotation" or group.startswith(skip):continue
        text=" ".join(u["text"] for u in units)
        ctx=units[0].get("context","")
        if group.startswith("table.") and group.rsplit(".",1)[-1].isdigit():
            _,tid,i=group.split(".")
            table=next(t for t in report["tables"] if t["id"]==tid)
            text=table["rows"][int(i)]
        if group=="flow":
            flow=report.get("flow_diagram",{});text=list(flow.get("steps",[]))+[flow.get("caption","")]
        for code in slot_text_issues(group,text,ctx):
            out.setdefault(group,{"field":group,"code":code,
               "detail":"독자용 한국어 문장으로 수정하고 사실 및 원문 근거를 유지" if code=="report_language_mismatch"
                         else "내부 근거 ID를 제거하고 검증된 출처 표기는 코드에 맡김",
               "classification":"editorial"})
    # Headers are presentation labels, not separately enumerated claim text.
    # Local repairs still own their exact code-derived table position.
    for table in report.get("tables",[]):
        for i,header in enumerate(table.get("headers",[])):
            group=f"table.{table.get('id')}.header.{i}"
            for code in slot_text_issues(group,header,"근거" if alias_only(header) else ""):
                out[group]={"field":group,"code":code,"detail":"표의 독자용 열 제목을 한국어로 표시하고 내부 ID를 제거","classification":"editorial"}
    # Exact paper titles/author names are exempt, but reading descriptions are prose.
    for i,item in enumerate(report.get("further_reading",[])):
        if isinstance(item,dict):
            for code in slot_text_issues(f"reading.{i}",item.get("reason","")):
                out[f"reading.{i}"]={"field":f"reading.{i}","code":code,"detail":"한국어 설명 및 내부 ID 제거","classification":"editorial"}
    # Translation in quotation must be Korean; original-language quote remains exempt.
    q=report.get("quotation",{})
    if q.get("source_language") not in ("ko","kor") and english_prose(q.get("korean_translation")):
        out["quotation"]={"field":"quotation","code":"report_language_mismatch","detail":"원문은 보존하고 한국어 번역만 수정","classification":"editorial"}
    return list(out.values())


def require_editorial_quality(report):
    issues=editorial_issues(report)
    print("Final visible editorial check: "+json.dumps({"issues":len(issues),"fields":[{"field":i["field"],"code":i["code"]} for i in issues]}))
    if issues:
        problem=UnsupportedEvidenceError("독자용 문장·내부 ID 편집 검증 실패",code=issues[0]["code"],field=issues[0]["field"])
        problem.issues=issues
        raise problem
