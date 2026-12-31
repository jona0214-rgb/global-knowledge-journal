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
    "technical term may retain the original spelling in parentheses. For first reader-facing mention use Korean name or standard Korean term (exact original spelling), subsequently use Korean consistently. "
    "Prefer accepted Korean technical translations and verified native pronunciation for proper names, not literal machine transliteration. "
    "Do not introduce unverified names. Preserve exact bibliographic titles and original quotations. Never return foreign explanatory sentences or mixed-script fragments. "
    "Internal aliases p1, p2, p1~p12, source_1, passage_ids and group IDs are wire-only; never include them in visible strings or table cells. "
    "The code renders verified numeric citations. Do not create a separate evidence-ID column."
)

WIRE_FOOTNOTE=re.compile(r"\[\^[A-Za-z0-9_-]{1,20}\]")
# Observed nonsensical translation fragments. Ambiguous meaning is repaired
# against original evidence rather than guessed.
BAD_READER_FRAGMENT=re.compile(r"조람\s*습지|댄스\s*서식지|초기사회\s*복구|제품된\s*자연\s*기반")
ALIAS_LIST=re.compile(r"^\s*p\d{1,4}(?:\s*[,，;/~∼～–—-]\s*p\d{1,4})*\s*$")
INTERNAL_MARK=re.compile(r"(?<![A-Za-z0-9_])(?:source_\d+|passage_ids?|additional_ref_[123]|source_fact_cards|section\.0\d(?:-\d)?\.\d+)(?![A-Za-z0-9_])",re.I)
CONTEXT_ALIAS=re.compile(r"(?:근거\s*(?:ID|아이디)?|passage\s*ID|evidence\s*ID)\s*[:：]?\s*p\d{1,4}(?:\s*[,，]\s*p\d{1,4})*",re.I)
EVIDENCE_HEADERS={"근거","근거id","근거번호","원문근거","출처","출처id","출처번호","evidence","evidenceid","passageid","passageids","sourcekeys","references"}
MULTI_ALIAS=re.compile(r"(?<![A-Za-z0-9_])p\d{1,4}(?:\s*(?:[,，;/~∼～–—-]|부터)\s*p\d{1,4})+(?![A-Za-z0-9_])")
PAREN_ALIAS=re.compile(r"[（(]\s*p(?:[1-9]|[1-9]\d{1,2})\s*[）)]")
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

# Short original name/term in parentheses following Korean is allowed. Never
# treat an entire foreign sentence or long quotation as a vocabulary gloss.
PAREN_GLOSS=re.compile(r"(?<=[가-힣0-9])\s*\(([^()]{1,120})\)")

def unpaired_foreign_script(text):
    if not isinstance(text,str) or not ko_enabled():return False
    def remove_gloss(m):
        val=m[1]
        if len(val.split())<=8 and len(val)<=90 and not re.search(r"[.!?。！？;]",val):return " "
        return m[0]
    text=PAREN_GLOSS.sub(remove_gloss,re.sub(r"https?://\S+"," ",text))
    # Cyrillic, Arabic, Hebrew etc. in mixed Korean prose are strong signals.
    # One Greek letter or scientific symbol can be legitimate; isolated Hanja
    # (one/two characters) remain allowed. Parenthetical native spellings stay.
    if re.search(r"[\u0400-\u052f]{2,}|[\u0590-\u08ff]{2,}|[\u0900-\u0eff]{2,}|[\u3040-\u30ff]+|[\u3400-\u9fff]{3,}|[\u0370-\u03ff]{3,}",text):return True
    return False

def alias_only(text):
    return isinstance(text,str) and bool(ALIAS_LIST.fullmatch(text))

def visible_internal(text,*,alias_cell=False):
    return isinstance(text,str) and (bool(WIRE_FOOTNOTE.search(text) or INTERNAL_MARK.search(text) or CONTEXT_ALIAS.search(text) or MULTI_ALIAS.search(text) or ALIAS_PROSE.search(text) or PAREN_ALIAS.search(text) and not re.search(r"단백질|유전자|polypeptide|protein|gene",text,re.I)) or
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
        if visible_internal(value,alias_cell=evidence_header or (alias_only(value) and bool(re.search(r"[,，;/~∼～–—-]",value)))):
            result.add("visible_internal_evidence_id")
        if reading and isinstance(text,list) and i==1:continue
        if isinstance(value,str) and BAD_READER_FRAGMENT.search(value):result.add("reader_translation_fragment")
        if unpaired_foreign_script(value) or english_prose(value) or (isinstance(value,str) and any(english_prose(s) for s in re.split(r"(?<=[.!?。！？])\s+",value))):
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
                         else "의미가 불명확한 오역·오탈자를 실제 원문과 대조하여 수정" if code=="reader_translation_fragment"
                         else "내부 근거 ID를 제거하고 검증된 출처 표기는 코드에 맡김",
               "classification":"editorial"})
    # Headers are presentation labels, not separately enumerated claim text.
    # Local repairs still own their exact code-derived table position.
    for table in report.get("tables",[]):
        for i,header in enumerate(table.get("headers",[])):
            group=f"table.{table.get('id')}.header.{i}"
            for code in slot_text_issues(group,header,"근거" if alias_only(header) else ""):
                out[group]={"field":group,"code":code,"detail":"표의 독자용 열 제목을 한국어로 표시하고 내부 ID를 제거","classification":"editorial"}
    for i,item in enumerate(report.get("term_box",{}).get("items",[])):
        for code in slot_text_issues(f"term.{i}.label",item.get("term","")):
            out[f"term.{i}.label"]={"field":f"term.{i}.label","code":code,"detail":"한국어 용어(원문) 형식으로 표시하되 원래 개념을 바꾸지 않음","classification":"editorial"}
    # Exact paper titles/author names are exempt, but reading descriptions are prose.
    for i,item in enumerate(report.get("further_reading",[])):
        if isinstance(item,dict):
            for code in slot_text_issues(f"reading.{i}",item.get("reason","")):
                out[f"reading.{i}"]={"field":f"reading.{i}","code":code,"detail":"한국어 설명 및 내부 ID 제거","classification":"editorial"}
    # Translation in quotation must be Korean; original-language quote remains exempt.
    q=report.get("quotation",{})
    if q.get("kind")=="paraphrase" and any(visible_internal(q.get(k)) for k in ("quote","korean_translation")):
        out["quotation"]={"field":"quotation","code":"visible_internal_evidence_id","detail":"독자용 요약에서 내부 근거 ID 제거, 원문의 의미와 출처 유지","classification":"editorial"}
    if q.get("source_language") not in ("ko","kor") and (english_prose(q.get("korean_translation")) or unpaired_foreign_script(q.get("korean_translation"))):
        out["quotation"]={"field":"quotation","code":"report_language_mismatch","detail":"원문은 보존하고 한국어 번역만 수정","classification":"editorial"}
    return list(out.values())


def require_editorial_quality(report):
    issues=editorial_issues(report)
    print("Final visible editorial check: "+json.dumps({"issues":len(issues),"fields":[{"field":i["field"],"code":i["code"]} for i in issues]}))
    if issues:
        problem=UnsupportedEvidenceError("독자용 문장·내부 ID 편집 검증 실패",code=issues[0]["code"],field=issues[0]["field"])
        problem.issues=issues
        raise problem


# Sentence-final, exclusively lower-case passage-range markers are formatted
# citations, not words of a claim. Do not strip stand-alone labels, ranges in
# a sentence, formulae, reference titles or original quotes.
CITATION_RANGE=re.compile(r"\s*[（(]\s*p\d{1,4}\s*[,，;/~∼～–—-]\s*p\d{1,4}(?:\s*[,，;/~∼～–—-]\s*p\d{1,4})*\s*[）)](?=\s*[.!?。！？]|\s*$)")

def remove_wire_range_citations(report):
    changed=[]
    for sec in report.get("sections",[]):
        for i,text in enumerate(sec.get("body",[])):
            if not isinstance(text,str):continue
            # A marker with a direct scientific/experimental label is ambiguous.
            # Leave it for targeted review instead of silently altering meaning.
            if re.search(r"유전자|단백질|실험군|표본|샘플|protein|gene|samples?|specimen",text,re.I):continue
            revised=CITATION_RANGE.sub("",text)
            revised=re.sub(r"\s*\[\^[A-Za-z0-9_-]{1,20}\](?=\s*(?:[.!?。！？]|$))","",revised)
            if revised!=text:
                sec["body"][i]=revised;changed.append(f"section.{sec['id']}.{i}")
    if changed:
        for k in ("_claim_audit","_quality_audit","claim_citations"):report.pop(k,None)
        print("Removed visible citation-only range aliases: "+json.dumps(changed))
    return changed

def correct_known_reader_typos(report):
    """Narrow presentation-only corrections of observed unambiguous typos.
    Original source titles, URLs, quotes, evidence IDs and factual wording are
    excluded. A changed text still invalidates previous proof."""
    changed=[]
    def edit(obj,key,field):
        old=obj[key] if isinstance(obj,list) else obj.get(key)
        if not isinstance(old,str):return
        new=re.sub(r"(?<![가-힣])습지고\s+기능", "습지 기능",old)
        new=re.sub(r"제품된(?=\s*자연\s*기반\s*해법)", "적용된",new)
        if new!=old:obj[key]=new;changed.append(field)
    for sec in report.get("sections",[]):
        for i in range(len(sec.get("body",[]))):edit(sec["body"],i,f"section.{sec['id']}.{i}")
    for i,item in enumerate(report.get("term_box",{}).get("items",[])):edit(item,"description",f"term.{i}")
    for i,item in enumerate(report.get("section_notes",[])):
        edit(item,"body",f"note.{i}");edit(item,"caption",f"note.{i}")
    edit(report,"subtitle","subtitle")
    if isinstance(report.get("abstract"),list):
        for i in range(len(report["abstract"])):edit(report["abstract"],i,f"abstract.{i}")
    else:edit(report,"abstract","abstract")
    edit(report.get("summary_note",{}),"body","summary_note")
    for t in report.get("tables",[]):
        if t.get("id")=="table_4":
            for i,row in enumerate(t.get("rows",[])):
                if len(row)==3:edit(row,0,f"table.table_4.{i}");edit(row,2,f"table.table_4.{i}")
            continue # exact bibliographic cells untouched
        tid=t.get("id")
        edit(t,"title",f"table.{tid}.title");edit(t,"caption",f"table.{tid}.caption")
        for i in range(len(t.get("headers",[]))):edit(t["headers"],i,f"table.{tid}.header.{i}")
        for i,row in enumerate(t.get("rows",[])):
            for j in range(len(row)):edit(row,j,f"table.{tid}.{i}.{j}")
    flow=report.get("flow_diagram",{})
    for i in range(len(flow.get("steps",[]))):edit(flow["steps"],i,"flow")
    edit(flow,"caption","flow")
    for i,item in enumerate(report.get("further_reading",[])):
        edit(item,"reason",f"reading.{i}")
    for i,item in enumerate(report.get("takeaways",[])):
        if isinstance(item,dict):edit(item,"body",f"takeaway.{i}")
    if changed:
        for k in ("_claim_audit","_quality_audit","claim_citations"):report.pop(k,None)
        print("Reader typo correction: "+json.dumps(changed))
    return changed


def prepare_reader_editorial(report,evidence):
    """Run deterministic non-factual transformations before independent audit.
    Never call after a successful audit; any changed text invalidates old proofs."""
    from .reading_table import canonicalize_reading_table
    from .korean_terms import normalize_korean_terms
    normalize_korean_terms(report,evidence)
    correct_known_reader_typos(report)
    remove_wire_range_citations(report)
    # Binding/qualification is independently enforced by validate_source_bindings
    # at the writer/reviewer entry point. Do not manufacture bibliography from
    # an incomplete or mismatched packet; the ordinary source gate will reject it.
    sources=report.get("sources",[])
    from .source_observation import enabled
    if len(sources)==len(evidence) and (len(evidence)==6 or (enabled() and 1<=len(evidence)<=6)) and all(s.get("url")==d.get("url") and s.get("title")==d.get("title") and s.get("publisher")==d.get("publisher") for s,d in zip(sources,evidence)):
        canonicalize_reading_table(report,evidence)
    strip_redundant_alias_columns(report)
