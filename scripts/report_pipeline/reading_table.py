"""Code-owned reading bibliography; model chooses only source selectors and questions.
No new document, author, URL or source approval is introduced here.
"""
from __future__ import annotations
import re,json
from .source_evidence import EvidenceError

HEADERS=["관심사","읽을 자료","확인할 질문"]
TITLE="<표4> 더 읽을 거리"
CAPTION="관심 분야별 심화 자료와 확인할 질문"
SELECTOR=re.compile(r"(?:^source_(\d+)$|\[source_(\d+)\]\s*$)",re.I)
NUMBER=re.compile(r"\[(\d+)\]\s*$")

def reading_cell(source,number):
    return f"{source['title']} [{number}]"

def bound_reading_number(cell,sources):
    """Only an exact code-generated bibliography string binds a public row."""
    if not isinstance(cell,str):return None
    m=NUMBER.search(cell)
    if not m:return None
    n=int(m[1])
    return n if 1<=n<=len(sources) and cell==reading_cell(sources[n-1],n) else None

def _selector(cell,sources):
    if not isinstance(cell,str):return None
    cell=cell.strip()
    if n:=bound_reading_number(cell,sources):return n
    m=SELECTOR.search(cell)
    if m:
        n=int(m[1] or m[2]);return n if 1<=n<=len(sources) else None
    matches=[i for i,s in enumerate(sources,1) if cell==s.get('title')]
    return matches[0] if len(matches)==1 else None

def question_key(text):
    return re.sub(r"[^가-힣A-Za-z0-9]","",text.casefold())


def reading_plan_schema(keys):
    from .passage_index import strict_object
    return {"type":"array","minItems":min(3,len(keys)),"maxItems":min(5,len(keys)),"items":strict_object({
        "interest":{"type":"string"},"source_key":{"type":"string","enum":list(keys)},"question":{"type":"string"}})}


def apply_reading_plan(report,plan,evidence):
    """Decode independent reading rows before any display/canonical audit.
    Source selectors are structured, never model-authored bibliographies."""
    if not isinstance(plan,list):return False
    rows=[];bad=0
    for row in plan:
        if not isinstance(row,dict) or set(row)!={"interest","source_key","question"} or not all(isinstance(x,str) for x in row.values()):bad+=1;continue
        rows.append([row['interest'],row['source_key'],row['question']])
    report['tables']=[t for t in report.get('tables',[]) if t.get('id')!='table_4' and t.get('placement_hint')!='08']
    report['tables'].append({'id':'table_4','placement_hint':'08','title':TITLE,'headers':HEADERS.copy(),'rows':rows,'caption':CAPTION})
    print('Reading plan shape: '+json.dumps({'rows':len(rows),'malformed':bad}))
    return canonicalize_reading_table(report,evidence)


# Neutral, distinct source-focused reading prompts; none assert a new fact.
FALLBACKS=(
    ('연구 근거','연구의 핵심 질문과 실제로 확인한 결과는 무엇인가?'),
    ('비교·맥락','이 자료가 다루는 시기와 지역적 맥락은 무엇인가?'),
    ('분석 범위','자료의 분석 방법과 적용 범위에는 어떤 제약이 있는가?'),
    ('사업·사례','기관이 설명하는 실제 조치와 그 평가 기준은 무엇인가?'),
    ('관리와 평가','어떤 기준이나 후속 자료로 변화의 정도를 확인할 수 있는가?'),
    ('기본 개념','이 자료의 핵심 개념은 어떤 조건에서 적용할 수 있는가?'),
)


def canonicalize_reading_table(report,evidence):
    """Rebuild only table4 and its duplicate reading metadata. Invalid selectors
    are discarded, never guessed. Fallback questions are neutral prompts pointing
    to actual selected originals, not new facts or an exemption from claim review.
    """
    sources=report.get('sources',[])
    from .source_observation import enabled
    minimum=min(3,len(evidence)) if enabled() and evidence else 3
    if not isinstance(sources,list) or len(sources)!=len(evidence) or len(sources)<minimum:
        raise EvidenceError('읽을거리 원문 목록과 보고서 출처 불일치')
    for s,d in zip(sources,evidence):
        if not s.get('title') or not s.get('url') or any(s.get(k)!=d.get(k) for k in ('url','title','publisher')):
            raise EvidenceError('읽을거리 원문 서지정보 불일치')
    tables=report.get('tables',[])
    found=[t for t in tables if t.get('id')=='table_4' or t.get('placement_hint')=='08']
    if len(found)>1:raise EvidenceError('읽을거리 표가 중복됨')
    old=found[0] if found else {}
    from .editorial_quality import slot_text_issues
    rows=[];used=set();questions=set();interests=set();reasons={}
    def reject(code):reasons[code]=reasons.get(code,0)+1
    for row in old.get('rows',[]):
        if not isinstance(row,list) or len(row)!=3 or not all(isinstance(x,str) and x.strip() for x in row):
            reject('row_shape');continue
        interest,cell,question=row
        n=_selector(cell,sources)
        if not n:reject('invalid_source_selector');continue
        if n in used:reject('duplicate_source');continue
        if not question.strip().endswith(('?','？')):reject('not_question');continue
        if slot_text_issues('reading.question',[interest,question]):reject('language_or_internal_id');continue
        qkey=question_key(question);ikey=question_key(interest)
        if interest.strip()=='원문 심화 읽기' and question.strip()=='이 자료가 직접 설명하는 내용과 적용 범위는 무엇인가?':reject('legacy_generic_fallback');continue
        if qkey in questions or ikey in interests:reject('duplicate_question_or_interest');continue
        used.add(n);questions.add(qkey);interests.add(ikey);rows.append([interest.strip(),reading_cell(sources[n-1],n),question.strip()])
        if len(rows)==5:break
    fallback=0
    for n,s in enumerate(sources,1):
        if len(rows)>=minimum:break
        if n in used:continue
        preferred=FALLBACKS[(n-1)%len(FALLBACKS)]
        interest,question=next((x for x in [preferred,*FALLBACKS] if question_key(x[0]) not in interests and question_key(x[1]) not in questions),preferred)
        rows.append([interest,reading_cell(s,n),question])
        questions.add(question_key(question));interests.add(question_key(interest));used.add(n);fallback+=1
    new={'id':'table_4','title':TITLE,'headers':HEADERS.copy(),'rows':rows,'caption':CAPTION,'placement_hint':'08'}
    # Hidden alternative rendered only if table4 missing. Preserve no AI-made
    # author/title: publisher is an actual institutional/bibliographic identity.
    reading=[{'title':sources[bound_reading_number(r[1],sources)-1]['title'],
              'author':sources[bound_reading_number(r[1],sources)-1]['publisher'],
              'reason':r[2]} for r in rows]
    changed=old!=new or report.get('further_reading')!=reading
    if changed:
        if found:tables[tables.index(old)]=new
        else:tables.append(new)
        report['tables']=tables;report['further_reading']=reading
        for k in ('_claim_audit','claim_citations','_quality_audit'):report.pop(k,None)
    print('Reading table bibliography: '+json.dumps({'rows':len(rows),'rejected_selectors_or_questions':sum(reasons.values()),'rejection_reasons':reasons,'neutral_fallback_rows':fallback,'changed':changed}))
    return changed


def verify_reading_table(report):
    """Exact public source binding without any live or model lookup."""
    sources=report.get('sources',[])
    found=[t for t in report.get('tables',[]) if t.get('id')=='table_4']
    if not found:return False
    if len(found)!=1:raise EvidenceError('읽을거리 표 중복')
    table=found[0];rows=table.get('rows',[])
    from .source_observation import is_observed_report,enabled
    minimum=min(3,len(sources)) if sources and (is_observed_report(report) or enabled()) else 3
    if table.get('headers')!=HEADERS or not minimum<=len(rows)<=5:raise EvidenceError('읽을거리 표 형식 오류')
    numbers=[];reading=[];questions=set();interests=set()
    for row in rows:
        if not isinstance(row,list) or len(row)!=3 or not (n:=bound_reading_number(row[1],sources)) or n in numbers:
            raise EvidenceError('읽을거리 출처 번호·제목 불일치')
        if not all(isinstance(v,str) and v.strip() for v in row) or not row[2].strip().endswith(('?','？')) or question_key(row[2]) in questions or question_key(row[0]) in interests:
            raise EvidenceError('읽을거리 관심사 또는 확인 질문 중복')
        questions.add(question_key(row[2]));interests.add(question_key(row[0]));numbers.append(n);reading.append({'title':sources[n-1]['title'],'author':sources[n-1]['publisher'],'reason':row[2]})
    if report.get('further_reading')!=reading:raise EvidenceError('읽을거리 서지정보 중복 목록 불일치')
    return True
