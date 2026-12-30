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

def canonicalize_reading_table(report,evidence):
    """Rebuild only table4 and its duplicate reading metadata. Invalid selectors
    are discarded, never guessed. Fallback questions are neutral prompts pointing
    to actual selected originals, not new facts or an exemption from claim review.
    """
    sources=report.get('sources',[])
    if not isinstance(sources,list) or len(sources)!=len(evidence) or len(sources)<3:
        raise EvidenceError('읽을거리 원문 목록과 보고서 출처 불일치')
    for s,d in zip(sources,evidence):
        if not s.get('title') or not s.get('url') or any(s.get(k)!=d.get(k) for k in ('url','title','publisher')):
            raise EvidenceError('읽을거리 원문 서지정보 불일치')
    tables=report.get('tables',[])
    found=[t for t in tables if t.get('id')=='table_4' or t.get('placement_hint')=='08']
    if len(found)>1:raise EvidenceError('읽을거리 표가 중복됨')
    old=found[0] if found else {}
    from .editorial_quality import slot_text_issues
    rows=[];used=set();discarded=0
    for row in old.get('rows',[]):
        if not isinstance(row,list) or len(row)!=3 or not all(isinstance(x,str) and x.strip() for x in row):
            discarded+=1;continue
        interest,cell,question=row
        n=_selector(cell,sources)
        if not n or n in used or not question.strip().endswith(('?','？')) or slot_text_issues('reading.question',[interest,question]):
            discarded+=1;continue
        used.add(n);rows.append([interest.strip(),reading_cell(sources[n-1],n),question.strip()])
        if len(rows)==5:break
    fallback=0
    for n,s in enumerate(sources,1):
        if len(rows)>=3:break
        if n in used:continue
        rows.append(['원문 심화 읽기',reading_cell(s,n),'이 자료가 직접 설명하는 내용과 적용 범위는 무엇인가?'])
        used.add(n);fallback+=1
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
    print('Reading table bibliography: '+json.dumps({'rows':len(rows),'rejected_selectors_or_questions':discarded,'neutral_fallback_rows':fallback,'changed':changed}))
    return changed


def verify_reading_table(report):
    """Exact public source binding without any live or model lookup."""
    sources=report.get('sources',[])
    found=[t for t in report.get('tables',[]) if t.get('id')=='table_4']
    if not found:return False
    if len(found)!=1:raise EvidenceError('읽을거리 표 중복')
    table=found[0];rows=table.get('rows',[])
    if table.get('headers')!=HEADERS or not 3<=len(rows)<=5:raise EvidenceError('읽을거리 표 형식 오류')
    numbers=[];reading=[]
    for row in rows:
        if not isinstance(row,list) or len(row)!=3 or not (n:=bound_reading_number(row[1],sources)) or n in numbers:
            raise EvidenceError('읽을거리 출처 번호·제목 불일치')
        numbers.append(n);reading.append({'title':sources[n-1]['title'],'author':sources[n-1]['publisher'],'reason':row[2]})
    if report.get('further_reading')!=reading:raise EvidenceError('읽을거리 서지정보 중복 목록 불일치')
    return True
