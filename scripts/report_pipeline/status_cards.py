"""Source-only named activity lifecycle assertions.
Precision-first: explicit, same-subject, same-phase and time-compatible
contradictions only. Unknown, multi-phase, historical and conflicting
originals remain with independent semantic review. Never approve via regex.
"""
from __future__ import annotations
import re
import hashlib
from .passage_index import UnsupportedEvidenceError
from .source_documents import GAP
from .source_fact_cards import norm_name,mentions_subject
from .claim_context import reference_context

def sha(t):return hashlib.sha256(t.encode("utf-8")).hexdigest()

# Activity, not document genre; use the nearest named activity before a
# status verb. Generic project status is NOT automatic construction status.
EN_PHASES={
 "construction":r"\b(?:construction|building work|installation|restoration|rehabilitation)\b",
 "operation":r"\b(?:operation|operations|service delivery|commercial service)\b",
 "followup":r"\b(?:monitoring|maintenance|management|follow.up|post.construction survey)\b",
 "research":r"\b(?:study|research|trial|experiment|analysis|evaluation)\b",
 "recruitment":r"\b(?:recruitment|enrollment|enrolment|registration)\b",
 "development":r"\b(?:development|design|engineering design)\b",
 "policy_implementation":r"\b(?:implementation|enforcement|rollout)\b",
 "policy_approval":r"\b(?:authorization|authorisation|approval|adoption|ratification)\b",
}
KO_PHASES={
 "construction":r"건설|시공|복원\s*(?:공사|사업)?|공사|설치|재건",
 "operation":r"운영|가동|상업\s*운전|서비스\s*제공",
 "followup":r"모니터링|유지\s*관리|사후\s*관리|유지\s*보수|후속\s*조사",
 "research":r"연구|실험|시험|분석|평가",
 "recruitment":r"모집|등록|접수",
 "development":r"개발|설계",
 "policy_implementation":r"시행|집행|발효|이행",
 "policy_approval":r"승인|인가|채택|비준",
}
EN_STATES={"completed":r"completed|finished|complete","ongoing":r"in progress|underway|ongoing|continu(?:es|ing)",
           "planned":r"planned|scheduled","suspended":r"suspended|paused","cancelled":r"cancelled|canceled|abandoned"}
KO_STATES={"completed":r"완료(?:되었|됐|하였|했|된|되|했)?|완공(?:되었|됐|하였|했|된|되)?|종료(?:되었|됐|하였|했|된|되)?",
           "ongoing":r"진행\s*중|수행\s*중|시행\s*중|계속\s*(?:되고|된다|중)|운영\s*중|가동\s*중",
           "planned":r"예정|계획(?:되어|돼|이다|중)","suspended":r"중단(?:되었|됐|되)?|일시\s*정지","cancelled":r"취소(?:되었|됐|되)?|철회(?:되었|됐|되)?"}
def named(patterns):return "(?:"+"|".join(f"(?P<{k}>{v})" for k,v in patterns.items())+")"
EN_CUE=re.compile(r"\b"+named(EN_STATES)+r"\b(?:\s+(?:in|as of|on|during|by)\s+(?:[A-Z][a-z]+\s+)?(?P<year>19\d{2}|20\d{2}|2100)\b)?",re.I)
EN_HEADER=re.compile(r"\b(?:project\s+)?status\s*[:：\-]?\s*"+named(EN_STATES)+r"\b",re.I)
KO_CUE=re.compile(named(KO_STATES)+r"(?:입니다|되었다|됐다|했다|되고 있다|이었다|이던|이다|다|인 상태|인 것으로|[.]|(?=\s|$))?")
YEARS=re.compile(r"(?<!\d)(?:19\d{2}|20\d{2}|2100)(?!\d)")
EN_UNCERTAIN=re.compile(r"\b(?:not|never|will|would|may|might|could|should|expected|estimated|predicted|if|to be|scheduled to|proposed to|until)\b",re.I)
EN_COMPARE=re.compile(r"\b(?:unlike|whereas|while|compared (?:with|to)|another project|other project|different project)\b",re.I)
EN_STAGE=re.compile(r"\b(?:phase|stage|segment|section|stage no\.?|phase no\.?)\s*(?:[0-9]+|[ivx]+|one|two|three|first|second|third)\b|\b(?:subproject|additional|new phase|reopened|resumed|extension of|expansion of)\b",re.I)
KO_UNCERTAIN=re.compile(r"아니|않|못했|미완|예상|추정|전망|가능성|가정|계획대로라면|완료될|진행될|예정이던|예정되었|예정됐다|예정돼|완료할|완공할")
KO_STAGE=re.compile(r"(?:제?\s*\d+\s*(?:단계|공구|구간|차)|추가\s*(?:공사|사업|단계)|후속\s*(?:공사|사업)|재개|재착공|확장\s*공사)")
PAST=re.compile(r"(?:당시|과거|이전|진행\s*중이었|진행\s*중이었다|진행\s*중이던|완료\s*전|완공\s*전)")
CURRENT=re.compile(r"현재|지금|아직|현시점")
SCOPE_WORD=re.compile(r"사업|프로젝트|계획|program|programme|project",re.I)
STATUS_POLICY=(
 "For named-project lifecycle claims, verify the actual activity phase and "
 "time, not merely a source passage with the case name. Project completion "
 "does not imply later operation, maintenance, research or monitoring ceased; "
 "an ongoing follow-up is not ongoing construction. Inspect explicit project_status_evidence "
 "when offered. It is original-only routing, not an approval; retain ambiguous or conflicting "
 "status as uncertain. Do not infer present status from an older dated ongoing report."
)

def _state(m,states):
    return next(k for k in states if m.groupdict().get(k) is not None)

def _phase(prefix,language):
    patterns=EN_PHASES if language=="en" else KO_PHASES
    matches=[(m.end(),len(m.group()),phase) for phase,pat in patterns.items()
             for m in re.finditer(pat,prefix,re.I)]
    if matches:return max(matches)[2]
    return "project" if SCOPE_WORD.search(prefix) else ""

def _identity(index,key):
    doc=index.documents[key];card=doc.get("draft_subject_identity",{})
    name=norm_name(card.get("named_subject_original",""));ko=norm_name(card.get("named_subject_ko",""))
    aliases=card.get("name_aliases",[])
    # Source owner must be grounded by the actual title and original.
    if not name or not mentions_subject(doc["title"],name,"",[]):return None
    pid=card.get("name_passage_id")
    if not pid:return None
    try:p=index.resolve(key,pid)
    except Exception:return None
    if not mentions_subject(p.text,name,"",[]):return None
    return (name,ko,aliases)

def _sentence_start(raw,pos):
    # Prefix to a status verb inside the same sentence. Avoid a decimal
    # point splitting a price or measurement. Never cross extraction gaps.
    base=max(0,pos-205);left=base;segment=raw[base:pos]
    for m in re.finditer(r"[.!?。！？\n|]",segment):
        i=base+m.start()
        if raw[i]=="." and i and i+1<len(raw) and raw[i-1].isdigit() and raw[i+1].isdigit():continue
        left=i+1
    gap=raw.rfind(GAP.strip(),left,pos)
    if gap>=0:left=gap+len(GAP.strip())
    return left

def source_status_cards(index,key):
    """Keep exact, indexed source spans and separate the phase from its state.
    No source text, status or date comes from a model's response."""
    identity=_identity(index,key)
    if identity is None:return []
    cache=getattr(index,"_status_cards",None)
    if cache is None:cache={};index._status_cards=cache
    name,_,_=identity
    if key in cache:return cache[key]
    d=index.documents[key];raw=d["document_text"];out=[]
    def add(lo,hi,phase,state,year,mode):
        if not phase or lo>=hi or GAP.strip() in raw[lo:hi]:return
        p=next((p for p in index.by_source[key] if p.start<=lo<hi<=p.end),None)
        if p is None:return
        h=sha(raw[lo:hi])
        card={"id":f"{key}.status.{lo}.{hi}.{h[:12]}","source_key":key,"passage_id":p.id,
              "status_start":lo,"status_end":hi,"status_sha256":h,"phase":phase,"state":state,
              "year":int(year) if year else None,"mode":mode,"subject_sha256":sha(name),
              "source_as_of":str(d.get("retrieved_at",""))[:10] if mode=="page_status" else ""}
        if card["id"] not in {x["id"] for x in out}:out.append(card)
    # The explicit status label is accepted ONLY next to the grounded
    # named title in the page head, not a generic 'completed' in a footer.
    for m in EN_HEADER.finditer(raw[:1000]):
        prefix=raw[max(0,m.start()-450):m.start()]
        if not mentions_subject(prefix,name,"",[]) or EN_STAGE.search(prefix):continue
        phase=_phase(d["title"],"en")
        # The named title is in the verified source; the precise label
        # offset stays separate from the title/name proof.
        add(m.start(),m.end(),phase,_state(m,EN_STATES),None,"page_status")
    for m in EN_CUE.finditer(raw):
        left=_sentence_start(raw,m.start());prefix=raw[left:m.start()]
        if not mentions_subject(prefix,name,"",[]):continue
        # Restrict to direct predicate, or named appositive with explicit
        # date, e.g. "restoration at [name], completed in 2016".
        near=prefix[-65:]
        direct=bool(re.search(r"(?:\b(?:is|are|was|were|has been|have been|had been|remains|remained|currently)\s*|,\s*)$",near,re.I))
        if not direct and not m["year"]:continue
        if EN_UNCERTAIN.search(near) or EN_STAGE.search(prefix) or EN_COMPARE.search(prefix):continue
        phase=_phase(prefix,"en")
        # Date-less 'complete' as an adjective or unrelated noun is not
        # a verified current state. Require a predicate for date-less text.
        if not direct and not m["year"]:continue
        # Whole named phase+status clause must be within exact retained
        # window. Use the cue offsets as evidence and require the named
        # prefix to occur in the SAME passage when possible.
        lo=left
        while lo<m.start() and raw[lo].isspace():lo+=1
        add(lo,m.end(),phase,_state(m,EN_STATES),m["year"],"named_predicate")
    # Korean public records: explicit named subject and status in one
    # clause, not a free-form translated English label.
    for m in KO_CUE.finditer(raw):
        if m.end()<=m.start():continue
        left=_sentence_start(raw,m.start());prefix=raw[left:m.start()]
        if not mentions_subject(prefix,name,"",[]):continue
        segment=raw[left:m.end()]
        if KO_UNCERTAIN.search(segment) or KO_STAGE.search(prefix):continue
        # Korean status noun alone is not enough; require clause ending.
        if not re.search(r"다[.!?]?\s*$|[.]$",segment):continue
        years=YEARS.findall(segment)
        add(left,m.end(),_phase(prefix,"ko"),_state(m,KO_STATES),years[0] if len(set(years))==1 else None,"named_predicate")
    cache[key]=out
    return out

def report_status(unit):
    """One unambiguous explicit activity state. Multi-phase, quoted,
    conditional or historical statements stay with independent AI review."""
    text=unit["text"]
    if KO_UNCERTAIN.search(text) or KO_STAGE.search(text) or re.search(r"에 따르면|일부\s*연구|라고\s*주장|라는\s*주장",text):return None
    hits=[]
    table=bool(unit.get("group","").startswith("table.") and unit["group"].rsplit(".",1)[-1].isdigit())
    headers=[x.strip() for x in unit.get("context","").split("|")[1:]] if table else []
    for m in KO_CUE.finditer(text):
        prefix=text[:m.start()]
        # A noun heading '완료 보고서' is not a statement.
        suffix=text[m.end():]
        if table:
            cell=text[:m.start()].count("|");tail=suffix.split("|",1)[0]
            if tail.strip(" ."):continue
            header=headers[cell] if cell<len(headers) else ""
            phase=_phase(header,"ko") or _phase(prefix.split("|")[-1],"ko") or _phase(prefix,"ko")
        else:
            if not re.search(r"다[.!?]?\s*$|[.!?]$|(?:^|\s)(?:되고 있다|되었다|됐다|이다|중이다|중이었다)\s*[.!?]?\s*$",text):continue
            if suffix and not re.fullmatch(r"\s*[.!?]?\s*",suffix):continue
            phase=_phase(prefix,"ko")
        # '운영 중' has its own phase even if the cue consumes the word.
        state=_state(m,KO_STATES)
        if state=="ongoing":
            if re.match(r"운영|가동",m.group()):phase="operation"
            elif re.match(r"시행",m.group()):phase="policy_implementation"
        if phase:hits.append((phase,state,m.start(),m.end()))
    if len(hits)!=1:return None
    phase,state,lo,hi=hits[0];years=YEARS.findall(text)
    return {"phase":phase,"state":state,"year":int(years[0]) if len(set(years))==1 else None,
            "ambiguous_time":len(set(years))>1,"historical":bool(PAST.search(text)),"current":bool(CURRENT.search(text)),
            "start":lo,"end":hi,"sha256":sha(text[lo:hi]),"as_of":unit.get("report_as_of","")}

def _owner(index,unit,keys):
    # If multiple owners are named in one assertion, no deterministic scope.
    # Explicit antecedent only; generic prior paragraphs aren't evidence.
    candidates=[]
    for k in keys:
        ident=_identity(index,k)
        if ident and mentions_subject(unit["text"],*ident):candidates.append(k)
    if not candidates:
        ante=reference_context(unit)
        if ante:
            candidates=[k for k in keys if (ident:=_identity(index,k)) and mentions_subject(ante,*ident)]
    names={_identity(index,k)[0] for k in candidates}
    return candidates if len(names)==1 else []

def status_candidates(index,unit,keys=None):
    r=report_status(unit)
    if not r:return []
    keys=set(keys if keys is not None else unit.get("source_keys",[]))
    return [c for k in _owner(index,unit,keys) for c in source_status_cards(index,k) if c["phase"]==r["phase"]]

def status_passage_ids(index,units):
    out={}
    for u in units:
        for c in status_candidates(index,u):
            out.setdefault(c["source_key"],set()).add(c["passage_id"])
    return out

def status_payload(choices,units):
    lookup={pid:a for a,(_,pid) in choices.lookup.items()}
    return {u["id"]:[{"card_id":c["id"],"phase":c["phase"],"state":c["state"],"year":c["year"],
                      "source_key":c["source_key"],"source_as_of":c["source_as_of"],"passage_alias":lookup[c["passage_id"]]}
                     for c in status_candidates(choices.index,u) if c["passage_id"] in lookup] for u in units if report_status(u)}

def writer_status_passage_ids(index):
    return {k:{c["passage_id"] for c in source_status_cards(index,k)} for k in index.documents}

def writer_status_payload(choices):
    lookup={pid:a for a,(_,pid) in choices.lookup.items()}
    return [{"card_id":c["id"],"source_key":k,"phase":c["phase"],"state":c["state"],"year":c["year"],
             "source_as_of":c["source_as_of"],"passage_alias":lookup[c["passage_id"]]} for k in choices.packet for c in source_status_cards(choices.index,k)
            if c["passage_id"] in lookup]

def check_status(unit,choices,selected_aliases):
    """Reject explicit contradictions on the same named activity. A past
    'ongoing' record cannot establish today's ongoing state. Ambiguous or
    conflicting evidence does not grant an automatic pass. No new model
    response fields; exact matching status proof comes from the code."""
    r=report_status(unit)
    if not r or r["ambiguous_time"]:return []
    keys={choices.resolve(a,unit["id"]).source_key for a in selected_aliases}
    cards=status_candidates(choices.index,unit,keys)
    if not cards:return []
    # If the report uses the earlier historical time, do not project a
    # later completion backwards. Likewise keep differing original states
    # in genuine conflict with the independent semantic reviewer.
    asof=r["year"]
    if asof is None and r["as_of"] and re.match(r"^\d{4}-",r["as_of"]):asof=int(r["as_of"][:4])
    if r["historical"] and r["year"] is None:return []
    eligible=[]
    for c in cards:
        if c["year"] is not None and asof is not None and c["year"]>asof:continue
        if r["year"] is not None and c["year"] is None and not r["current"]:continue
        # Undated page status is as-of retrieval, not an assertion about a
        # much earlier target report. A verified dated body clause still counts.
        retrieved=str(choices.index.documents[c["source_key"]].get("retrieved_at",""))[:4]
        if c["year"] is None and asof is not None and retrieved.isdigit() and int(retrieved)>asof:continue
        if r["state"] in {"ongoing","planned"} and c["state"]=="completed" and r["year"] is not None and c["year"] is not None and r["year"]<=c["year"]:continue
        eligible.append(c)
    if not eligible:return []
    dated=[c for c in eligible if c["year"] is not None]
    if dated:
        latest=max(c["year"] for c in dated)
        eligible=[c for c in eligible if c["year"] is None or c["year"]==latest]
    states={c["state"] for c in eligible}
    if len(states)!=1:return []
    state=next(iter(states))
    # A completed/cancelled activity cannot be presently unfinished
    # without explicit evidence of a distinct later phase or reopening.
    current_label=any(c["mode"]=="page_status" and c["source_as_of"] and c["source_as_of"]==r["as_of"] for c in eligible)
    if (r["state"] in {"planned","ongoing"} and state in {"completed","cancelled"}) or (current_label and r["state"]=="completed" and state in {"ongoing","planned","suspended"}) or (current_label and r["state"]=="ongoing" and state=="suspended"):
        raise UnsupportedEvidenceError("동일 사례·활동의 원문 명시 상태와 리포트 상태가 모순됨. 공사 완료, 운영, 사후 모니터링과 기준 시점을 구분",code="claim_activity_status_conflict",field=unit["id"])
    if state!=r["state"]:return []
    # Bind a matching status only if actually offered to the reviewer.
    # If it did not select this precise original passage, attach it from
    # the already explicitly selected SAME source, not another candidate.
    lookup={pid:a for a,(_,pid) in choices.lookup.items()}
    found=next((c for c in eligible if c["passage_id"] in lookup),None)
    if not found:return []
    p=choices.resolve(lookup[found["passage_id"]],unit["id"])
    if p.source_key not in keys:return []
    original=choices.index.documents[p.source_key]["document_text"]
    if sha(original[found["status_start"]:found["status_end"]])!=found["status_sha256"]:return []
    return [{**found,"report_start":r["start"],"report_end":r["end"],"report_sha256":r["sha256"],"report_as_of":r["as_of"]}]

def verify_status_proofs(unit,proofs,anchors):
    from .source_evidence import EvidenceError
    if not isinstance(proofs,list) or len(proofs)>1:raise EvidenceError("invalid activity status proof")
    r=report_status(unit)
    for p in proofs:
        a=anchors.get(p.get("passage_id"))
        if not r or not a or p.get("source_key")!=a["source_key"] or (p.get("phase"),p.get("state"))!=(r["phase"],r["state"]):
            raise EvidenceError("wrong activity status proof")
        if (p.get("report_start"),p.get("report_end"),p.get("report_sha256"),p.get("report_as_of"))!=(r["start"],r["end"],r["sha256"],r["as_of"]):
            raise EvidenceError("stale report status span")
        lo,hi=p.get("status_start"),p.get("status_end")
        h=p.get("status_sha256")
        if type(lo) is not int or type(hi) is not int or not a["start"]<=lo<hi<=a["end"] or not isinstance(h,str) or not re.fullmatch(r"[a-f0-9]{64}",h):
            raise EvidenceError("invalid original status span")
        if p.get("id")!=f"{p['source_key']}.status.{lo}.{hi}.{h[:12]}" or not re.fullmatch(r"[a-f0-9]{64}",str(p.get("subject_sha256",""))):
            raise EvidenceError("stale activity status card")
