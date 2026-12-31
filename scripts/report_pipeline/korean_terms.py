"""Presentation-only glossary. Original spelling stays attached to first use.
Never modify document text, exact source titles/URLs or original quotations.
Model-supplied translations remain tentative and subject to independent review.
"""
from __future__ import annotations
import json,re,unicodedata
from functools import lru_cache
from pathlib import Path

CONFIG=Path(__file__).resolve().parents[2]/'config'/'korean_terms.json'
PAIR=re.compile(r'^(?P<ko>[가-힣][가-힣0-9 ·\-]{1,60})\s*\((?P<original>[^()]{2,120})\)$')

def norm(s):return ' '.join(unicodedata.normalize('NFKC',str(s)).casefold().split())

@lru_cache(maxsize=1)
def configured_terms():
    return json.loads(CONFIG.read_text(encoding='utf-8'))['entries']

def known_name_aliases(original):
    name=norm(original)
    return [a for item in configured_terms() if name==norm(item['original']) or name.startswith(norm(item['original'])+' ')
            for a in [item['ko'],*item.get('aliases',[])]]

def _in_original(original,evidence):
    candidate=norm(original)
    return any(candidate in norm(d.get('title','')) or candidate in norm(d.get('document_text','')) for d in evidence)

def bind_writer_glossary(rows,evidence,cards=None):
    """Wire-only spelling proposals: original must appear in the selected
    document. The model's Korean label is not a factual verdict."""
    valid=[];bad=0
    for row in rows if isinstance(rows,list) else []:
        if len(valid)>=20:break
        if not isinstance(row,dict) or set(row)!={'original','ko','source_key'}:
            bad+=1;continue
        k=row['source_key'];o=row['original'];ko=row['ko']
        if not isinstance(k,str) or not re.fullmatch(r'source_[1-6]',k) or int(k.split('_')[1])>len(evidence) or not isinstance(o,str) or not isinstance(ko,str):
            bad+=1;continue
        d=evidence[int(k.split('_')[1])-1]
        if not 2<=len(o.strip())<=120 or not re.fullmatch(r'[가-힣][가-힣0-9 ·\-]{1,60}',ko.strip()) or not _in_original(o,[d]):
            bad+=1;continue
        item={'original':o.strip(),'ko':ko.strip(),'source_key':k}
        valid.append(item)
        identity=d.get('draft_subject_identity',{})
        card=(cards or {}).get(k,{})
        if norm(identity.get('named_subject_original',''))==norm(o):
            from .source_fact_cards import norm_name
            for x in (identity,card):
                x['name_aliases']=list(dict.fromkeys([*x.get('name_aliases',[]),norm_name(ko)]))
    if evidence:evidence[0]['draft_presentation_glossary']=valid
    print('Writer Korean terminology: '+json.dumps({'original_bound_candidates':len(valid),'rejected':bad,'independent_review_required':True}))
    return valid

def bind_repair_glossary(rows,evidence):
    """Merge repair-specific term proposals, retaining the existing writer
    glossary. bind_writer_glossary verifies exact original in its source.
    These are spelling hints, never approval of the term's meaning."""
    if not evidence:return []
    prior=list(evidence[0].get("draft_presentation_glossary",[]))
    accepted=bind_writer_glossary(rows,evidence)
    seen={(norm(x["original"]),norm(x["ko"]),x["source_key"]) for x in prior}
    combined=prior+[x for x in accepted if (norm(x["original"]),norm(x["ko"]),x["source_key"]) not in seen]
    evidence[0]["draft_presentation_glossary"]=combined[:40]
    return accepted


def build_glossary(report,evidence):
    rows={};orig_by_ko={};ambiguous=set()
    def add(original,ko,aliases=(),method=''):
        if not isinstance(original,str) or not isinstance(ko,str):return
        original=original.strip();ko=ko.strip();key=norm(original)
        if not 2<=len(original)<=120 or not any(ch.isalpha() and not ('가'<=ch<='힣') for ch in original) or not re.fullmatch(r'[가-힣][가-힣0-9 ·\-]{1,60}',ko):return
        if not _in_original(original,evidence):return
        if key in rows:
            # Source-bound model spelling for the same original is an alias,
            # not a replacement for the reviewed canonical spelling.
            if norm(ko)!=norm(rows[key]['ko']):rows[key]['aliases'].append(ko)
            return
        if norm(ko) in orig_by_ko:
            ambiguous.add(norm(ko));return
        orig_by_ko[norm(ko)]=key
        rows[key]={'original':original,'ko':ko,'aliases':list(aliases),'method':method}
    # Reviewed static mappings win over tentative model spelling. Never apply
    # an entry if its original is absent from all selected source documents.
    for x in configured_terms():add(x['original'],x['ko'],x.get('aliases',[]),'reviewed')
    for x in (evidence[0].get('draft_presentation_glossary',[]) if evidence else []):
        add(x.get('original'),x.get('ko'),method='writer_candidate')
    for d in evidence:
        x=d.get('draft_subject_identity',{})
        add(x.get('named_subject_original'),x.get('named_subject_ko'),method='grounded_name_candidate')
    for item in report.get('term_box',{}).get('items',[]):
        m=PAIR.fullmatch(str(item.get('term','')).strip())
        if m:add(m['original'],m['ko'],method='term_box_candidate')
    result=[x for x in rows.values() if norm(x['ko']) not in ambiguous or x['method']=='reviewed']
    owners={}
    for x in result:
        for a in [x['ko'],*x['aliases']]:owners.setdefault(norm(a),set()).add(norm(x['original']))
    for x in result:
        x['aliases']=list(dict.fromkeys(a for a in x['aliases'] if len(owners[norm(a)])==1))
    return result

def _patterns(item):
    terms=[item['original'],item['ko'],*item['aliases']]
    # A Korean term can take a grammatical particle, but should not match an
    # arbitrary interior of a compound. ASCII names may take Korean particles.
    def atom(x):
        start=r'(?<![A-Za-z0-9_가-힣])' if re.match(r'[가-힣]',x) else r'(?<![A-Za-z0-9_])'
        end=r'(?![A-Za-z0-9_])' if re.search(r'[A-Za-z0-9]$',x) else r'(?=$|[^가-힣A-Za-z0-9_]|[은는이가을를과와도에로의만]|에서|으로)'
        return start+re.escape(x)+end
    # Consume previously emitted bilingual pairs as one match, including when
    # a later repair repeats them. Do not translate arbitrary parentheses.
    aliases='(?:'+'|'.join(re.escape(x) for x in sorted(terms,key=len,reverse=True))+')'
    # Consume an existing bilingual pair or a known doubled/nested pair as
    # one unit. Never rewrite an arbitrary Korean phrase outside known aliases.
    pair=r'(?<![A-Za-z0-9_가-힣])(?:'+'|'.join((aliases+r'\s*\(')*depth+re.escape(item['original'])+r'\)'*depth for depth in (3,2,1))+')'
    return r'(?:'+pair+'|'+'|'.join(atom(x) for x in sorted(terms,key=len,reverse=True))+')'

def normalize_korean_terms(report,evidence):
    from .editorial_quality import ko_enabled
    if not ko_enabled():return []
    items=build_glossary(report,evidence)
    if not items:return []
    # Longest names first. One combined pass avoids recursively translating
    # English inside the original spelling just emitted by another term.
    items=sorted(items,key=lambda x:max(len(x['original']),len(x['ko']),*(len(y) for y in x['aliases']),0),reverse=True)
    rx=re.compile('(?:'+'|'.join(f'(?P<t{i}>{_patterns(x)})' for i,x in enumerate(items))+r')(?:(?P<josa>으로|은|는|이|가|을|를|과|와|로)(?=$|[^가-힣]|[도만의]))?',re.I)
    seen=set();changed=[]
    def edit(obj,key,field,*,reference=False):
        old=obj[key] if isinstance(obj,list) else obj.get(key)
        if not isinstance(old,str):return
        # Exact parenthetical originals belong to the reader. A shorter
        # dictionary entry must never partially translate a longer original
        # phrase inside parentheses. Complete bilingual pair matches begin
        # outside the parentheses and are safely canonicalized as a unit.
        protected=[(m.start()+1,m.end()-1) for m in re.finditer(r"\([^()]*[A-Za-z][^()]*\)",old)]
        def sub(m):
            if any(lo<=m.start()<hi for lo,hi in protected):return m.group()
            idx=next(i for i in range(len(items)) if m.group(f't{i}') is not None);item=items[idx];first=idx not in seen
            seen.add(idx)
            particle=m.group('josa') or ''
            last=item['ko'][-1]
            if '가'<=last<='힣' and particle:
                tail=(ord(last)-0xAC00)%28
                pairs={'은':'은' if tail else '는','는':'은' if tail else '는','이':'이' if tail else '가','가':'이' if tail else '가','을':'을' if tail else '를','를':'을' if tail else '를','과':'과' if tail else '와','와':'과' if tail else '와','으로':'으로' if tail not in (0,8) else '로','로':'으로' if tail not in (0,8) else '로'}
                particle=pairs[particle]
            display=f"{item['ko']}({item['original']})" if first or reference else item['ko']
            return display+particle
        new=rx.sub(sub,old)
        if new!=old:obj[key]=new;changed.append(field)
    # Topic title must match the scheduled topic exactly; keywords, source metadata,
    # source titles and actual original quotation are not rewritten.
    edit(report,'subtitle','subtitle')
    if isinstance(report.get('abstract'),list):
        for i in range(len(report['abstract'])):edit(report['abstract'],i,f'abstract.{i}')
    else:edit(report,'abstract','abstract.0')
    edit(report.get('summary_note',{}),'body','summary_note')
    edit(report.get('quotation',{}),'korean_translation','quotation')
    for s in report.get('sections',[]):
        sid=s.get('id');edit(s,'title',f'heading.{sid}')
        for i in range(len(s.get('body',[]))):edit(s['body'],i,f'section.{sid}.{i}')
        if sid=='02':
            for i,t in enumerate(report.get('term_box',{}).get('items',[])):
                edit(t,'term',f'term.{i}.label',reference=True);edit(t,'description',f'term.{i}')
            flow=report.get('flow_diagram',{})
            edit(flow,'title','flow.title')
            for i in range(len(flow.get('steps',[]))):edit(flow['steps'],i,'flow')
            edit(flow,'caption','flow')
        for t in report.get('tables',[]):
            if t.get('placement_hint')!=sid or t.get('id')=='table_4':continue
            prefix=f"table.{t['id']}";edit(t,'title',prefix+'.title')
            for i in range(len(t.get('headers',[]))):edit(t['headers'],i,prefix+'.header',reference=True)
            for i,row in enumerate(t.get('rows',[])):
                for j in range(len(row)):edit(row,j,prefix+f'.{i}')
            edit(t,'caption',prefix+'.caption')
    for i,n in enumerate(report.get('section_notes',[])):
        edit(n,'body',f'note.{i}');edit(n,'caption',f'note.{i}')
    for i,t in enumerate(report.get('takeaways',[])):
        if isinstance(t,dict):edit(t,'body',f'takeaway.{i}')
    for t in report.get('tables',[]):
        if t.get('id')=='table_4':
            for i,row in enumerate(t.get('rows',[])):
                if len(row)==3:
                    edit(row,0,f'table.table_4.{i}');edit(row,2,f'table.table_4.{i}')
    if changed:
        for k in ('_claim_audit','claim_citations','_quality_audit'):report.pop(k,None)
        print('Korean terminology normalization: '+json.dumps({'glossary_entries':len(items),'changed_groups':len(set(changed)),'independent_review_required':True}))
    return changed
