"""Narrow, code-owned checks of explicit categorical assertions.

A source's statement of what a named subject IS or IS NOT is different from
a related word elsewhere in an article. Extract only clear copular definitions
and explicit contrasts; ambiguous wording stays with independent semantic
review. Never require literal translation of a subject or predicate.
"""
from __future__ import annotations
from collections import defaultdict
import hashlib,re,unicodedata
from .passage_index import UnsupportedEvidenceError
from .source_evidence import EvidenceError

ROLES=("target","method","observed_result","expected_result","concept")
POLARITIES=("affirmed","negated")
INSTRUCTIONS=(
    "For explicit categorical definitions, targets, methods, observations and predictions, compare the SAME named subject and exact original relation including negation. "
    "The code may supply original_relation_cards and report_relation_checks. They are exact extracted explicit relations, not automatic semantic approval. "
    "A sentence defining a subject as a goal and explicitly NOT a method contradicts a report defining it as a method, even if another method is described nearby. "
    "A predicted result is not an observed result. When a matching original relation card is supplied, use its passage alias among your existing references; code binds the exact clause. "
    "If original or report wording is ambiguous or relations differ by attribution, investigate actual context; do not treat related words as proof. "
    "No extra output fields are required for relation checks."
)
def sha(t):return hashlib.sha256(t.encode("utf-8")).hexdigest()

def norm(t):
    t=unicodedata.normalize("NFKC",t).casefold()
    return " ".join(re.findall(r"[^\W_]+",t))

def subject_aliases(subject):
    """Only explicit literal bilingual names or the whole literal subject.
    Do not tokenize a subject into generic words or match a substring of a
    different concept (e.g. Stage 0 vs Stage 0 restoration)."""
    subject=subject.strip(" \"'‘’“”")
    parts=[subject]
    parts.extend(x for x in re.findall(r"[（(]([^()（）]{2,80})[）)]",subject) if re.search(r"[A-Za-z가-힣]",x))
    plain=re.sub(r"[（(][^()（）]*[）)]","",subject)
    parts.append(plain)
    bad={"it","this","that","these","those","they","we","i","he","she","the study","study","this study","연구","이 연구","이는","이것","그것","방법","목표","결과"}
    out=set()
    for v in parts:
        v=re.sub(r"^(?:the|a|an)\s+","",v.strip(),flags=re.I)
        n=norm(v)
        if n and n not in bad and 2<=len(n)<=100 and not n.isdigit():out.add(n)
    return sorted(out)

# Match only when the role noun is the complement head. Do not search for
# scattered role words in an unrelated relative clause.
EN_ROLE={
    "observed_result":r"(?:observed|measured|empirical|actual|recorded)\s+(?:results?|outcomes?|effects?|findings?)",
    "expected_result":r"(?:expected|predicted|projected|estimated|anticipated|forecast)\s+(?:results?|outcomes?|effects?|findings?)|predictions?|projections?|forecasts?",
    "target":r"targets?(?:\s+states?)?|goals?|objectives?",
    "method":r"methods?|techniques?|approach(?:es)?|procedures?|strateg(?:y|ies)",
    "concept":r"concepts?|frameworks?|definitions?",
}
KO_ROLE={
    "observed_result":r"(?:실제\s*)?(?:관측|관찰|측정|실측|실험)(?:된|한)?\s*(?:결과|성과|효과|변화)",
    "expected_result":r"(?:예측|예상|추정|전망|기대)(?:된|한)?\s*(?:결과|성과|효과|변화)|예측치|추정치|전망치",
    "target":r"목표(?:\s*상태)?|목적",
    "method":r"기법|방법|공법|접근법|절차|방식|수단",
    "concept":r"개념|정의|틀",
}
def named_roles(patterns):
    return "(?:"+"|".join(f"(?P<{k}>{v})" for k,v in patterns.items())+")"

EN_PREFIX=re.compile(r"^(?:it is (?:important|necessary|useful|worthwhile) to (?:note|emphasize|remember|recognize) that|note that|we emphasize that|specifically|in this context)[,:]?\s+",re.I)
EN_SUB=re.compile(r"^(?P<subject>[^,;:!?]{2,100}?)\s+(?:is defined as|is|are|was|were|constitutes|represents|refers to)\s+",re.I)
EN_HEAD=re.compile(r"(?P<neg>not\s+)?(?:(?:an?|the)\s+)?"
    r"(?:(?!not\b|but\b|and\b|or\b|that\b|which\b|to\b|for\b|of\b|by\b|with\b|is\b|are\b|was\b|were\b)[A-Za-z][A-Za-z-]*\s+){0,6}?"
    +named_roles(EN_ROLE)+r"(?=\b)(?=\s*(?:[,;.!?]|$|not\b|but\b|rather than\b|for\b|of\b|to\b|used\b|that\b|which\b))",re.I)
EN_CONTRAST=re.compile(r"\s*(?:,|;)?\s*(?:(?P<negative>not\b|but not\b|rather than\b|instead of\b)|(?P<affirmed>but\b|rather\b))\s+",re.I)
KO_SUB=re.compile(r"^(?P<subject>[^,;|.!?]{2,100}?)(?:은|는|이|가)\s+")
KO_CUE=re.compile(named_roles(KO_ROLE)+
    r"\s*(?:(?P<neg>(?:이|가|은|는)\s*아니라|(?:이|가|은|는)\s*아니(?:다|었다|고|며|라는)|(?:이|가)\s*아닌)|(?P<pos>이다|입니다|이었다|였다|이며|이고|다|라고\s*정의된다))"
    r"(?=\s|[,;.!?。！？]|$)")
# These words indicate that a paragraph may intentionally compare sources or
# quote a contrary view. Do not apply an automatic same-subject contradiction
# across such attribution/scope distinctions; independent review still applies.
ATTRIBUTED=re.compile(r"일부\s*(?:연구|학자|문헌)|다른\s*(?:연구|관점|견해)|에\s*따르면|관점에서는|논쟁|서로\s*다른|according to|some (?:studies|authors|researchers)|other (?:studies|authors)|debate|depending on the definition",re.I)

def sentence_spans(text):
    start=0
    for m in re.finditer(r"(?<=[.!?。！？])\s+|\n+|\s*\|\s*",text):
        lo,hi=start,m.start()
        while lo<hi and text[lo].isspace():lo+=1
        while hi>lo and text[hi-1].isspace():hi-=1
        if hi>lo:yield lo,hi
        start=m.end()
    lo,hi=start,len(text)
    while lo<hi and text[lo].isspace():lo+=1
    while hi>lo and text[hi-1].isspace():hi-=1
    if hi>lo:yield lo,hi

def _role(m):
    return next(k for k in ROLES if m.groupdict().get(k) is not None)

def extract_sentence(sentence,base=0):
    """Return only high-confidence explicit relations on one literal subject.
    This is a precision-first detector, not a general semantic parser."""
    found=[]
    ko=KO_SUB.match(sentence) if re.search(r"[가-힣]",sentence) else None
    if ko:
        subject=ko["subject"];aliases=subject_aliases(subject)
        if not aliases:return []
        # Match a direct role complement, not any later subordinate subject.
        comp=sentence[ko.end():]
        for m in KO_CUE.finditer(comp):
            # A role cue after an intervening finite sentence or separate
            # topical subject is not an assertion on the first subject.
            prefix=comp[:m.start()]
            between=prefix if not found else prefix[found[-1]["end"]-base-ko.end():]
            # Do not assign a later Korean topical/subject clause to the
            # preceding subject, including when it lacks a comma.
            if len(between)>70 or re.search(r"[가-힣A-Za-z0-9)）]+(?:은|는|이|가)\s+",between):
                if found:break
                continue
            role=_role(m);polarity="negated" if m["neg"] else "affirmed"
            lo=base+ko.end()+m.start();hi=base+ko.end()+m.end()
            found.append({"subject":subject,"aliases":aliases,"role":role,"polarity":polarity,"start":lo,"end":hi,"cue":m.group()})
        return found
    offset=0
    prefix=EN_PREFIX.match(sentence)
    if prefix:offset=prefix.end()
    sub=EN_SUB.match(sentence[offset:])
    if not sub:return []
    subject=sub["subject"];aliases=subject_aliases(subject)
    if not aliases:return []
    pos=offset+sub.end()
    m=EN_HEAD.match(sentence,pos)
    if not m:return []
    lo,hi=base+m.start(),base+m.end()
    found.append({"subject":subject,"aliases":aliases,"role":_role(m),"polarity":"negated" if m["neg"] else "affirmed","start":lo,"end":hi,"cue":m.group()})
    # A contrast inherits the SAME explicit copular subject. Do not infer
    # polarity from mere proximity to an unrelated method or result word.
    con=EN_CONTRAST.match(sentence,m.end())
    if con:
        second=EN_HEAD.match(sentence,con.end())
        if second:
            lo,hi=base+con.start(),base+second.end()
            polarity="negated" if con["negative"] or second["neg"] else "affirmed"
            found.append({"subject":subject,"aliases":aliases,"role":_role(second),"polarity":polarity,"start":lo,"end":hi,"cue":sentence[con.start():second.end()]})
    return found

def report_relations(unit):
    result=[]
    for lo,hi in sentence_spans(unit["text"]):
        for r in extract_sentence(unit["text"][lo:hi],lo):
            rid=f"rr.{r['start']}.{r['end']}.{r['role']}.{r['polarity']}.{sha(r['cue'])[:10]}"
            result.append({**r,"relation_id":rid})
    # A named target used as an applied "technique" is also a category
    # assertion even without a copula. Only known, explicitly paired
    # names are eligible. Exact original-negative proof is still required.
    from .korean_terms import configured_terms
    for item in sorted(configured_terms(),key=lambda x:len(x["ko"])):
        if not re.search(r"[A-Za-z]",item["original"]):continue
        label=item["ko"];original=item["original"]
        pattern=re.compile(re.escape(label)+r"(?:\s*\([^()]{1,90}\))?(?:\s*복원)?(?:\s*\([^()]{1,90}\))?['’”]?\s*(?:복원\s*)?(?:기법|공법|방법)(?:이|을|의)?\s*(?:적용|사용|채택|활용)")
        for m in pattern.finditer(unit["text"]):
            if any(r["role"]=="method" and m.start()<r["end"] and m.end()>r["start"] for r in result):continue
            cue=m.group()
            result.append({"subject":label,"aliases":sorted(set(subject_aliases(label+"("+original+")"))),
                           "role":"method","polarity":"affirmed","start":m.start(),"end":m.end(),"cue":cue,
                           "relation_id":f"rr.{m.start()}.{m.end()}.method.affirmed.{sha(cue)[:10]}"})
    return result

def _id(key,slo,lo,hi,role,polarity,h):
    return f"{key}.rel.{slo}.{lo}.{hi}.{role}.{polarity}.{h[:12]}"

def _source_relations(index,key):
    # A PassageIndex is runner-local and its originals are immutable; cache
    # document parsing, not approval or model judgments.
    cache=getattr(index,"_explicit_relation_cache",None)
    if cache is None:cache={};index._explicit_relation_cache=cache
    if key in cache:return cache[key]
    raw=index.documents[key]["document_text"];out=[]
    for slo,shi in sentence_spans(raw):
        if shi-slo>240:continue # cannot be proved by a single exact indexed original anchor
        sentence=raw[slo:shi]
        for r in extract_sentence(sentence,slo):
            h=sha(r["cue"]);rid=_id(key,slo,r["start"],r["end"],r["role"],r["polarity"],h)
            ps=[p.id for p in index.by_source[key] if p.start<=slo<shi<=p.end]
            if ps:
                out.append({**r,"relation_id":rid,"source_key":key,"sentence_start":slo,"sentence_end":shi,
                            "sentence_sha256":sha(sentence),"cue_sha256":h,"passage_ids":ps})
    cache[key]=out
    return out

def _same_subject(a,b):
    return sorted(set(a["aliases"])&set(b["aliases"]))

def candidate_relations(index,unit):
    report=report_relations(unit);result={}
    if not report:return result
    for key in unit["source_keys"]:
        if key not in index.documents:continue
        for s in _source_relations(index,key):
            if any(_same_subject(r,s) and r["role"]==s["role"] for r in report):
                result[s["relation_id"]]=s
    return result

def relation_passage_ids(index,units):
    wanted=defaultdict(set)
    for u in units:
        for s in candidate_relations(index,u).values():
            # Include one exact complete sentence even if the prior model
            # selected a less informative neighboring passage.
            wanted[s["source_key"]].add(s["passage_ids"][0])
    return wanted

def _shown_cards(choices,unit):
    cards={}
    for sid,s in candidate_relations(choices.index,unit).items():
        aliases=[a for a,(k,pid) in choices.lookup.items() if k==s["source_key"] and pid in s["passage_ids"]]
        if aliases:cards[sid]={**s,"passage_aliases":aliases}
    return cards

def writer_relation_cards(choices,limit_per_source=8):
    """Source-only hints for the existing writer call, only from visible
    indexed original passages. No model, no extra retrieval."""
    out=[]
    for key in choices.packet:
        count=0
        for r in _source_relations(choices.index,key):
            aliases=[a for a,(k,pid) in choices.lookup.items() if k==key and pid in r["passage_ids"]]
            if not aliases:continue
            out.append({**{k:r[k] for k in ("relation_id","subject","role","polarity","cue","source_key")},"passage_aliases":aliases})
            count+=1
            if count>=limit_per_source:break
    return out


def relation_payload(choices,units):
    result={}
    for u in units:
        rr=report_relations(u)
        if not rr:continue
        source=_shown_cards(choices,u)
        # The actual excerpt is already included in originals. Send explicit
        # cue and subject only, with exact anchor aliases to guide the model.
        result[u["id"]]={"report_relation_checks":[{k:r[k] for k in ("relation_id","subject","role","polarity","cue")} for r in rr],
                         "original_relation_cards":[{k:s[k] for k in ("relation_id","subject","role","polarity","cue","source_key","passage_aliases")} for s in source.values()]}
    return result

def check_relations(unit,choices,selected_aliases):
    """A matching literal named subject and explicit opposite polarity is a
    concrete contradiction. The model cannot turn that into a pass simply
    by selecting a nearby passage. No exact source/translation name match or
    competing/attributed discussion => ordinary independent semantic review.
    """
    reports=report_relations(unit);cards=_shown_cards(choices,unit);proofs=[]
    attributed=bool(ATTRIBUTED.search(unit["text"]))
    for r in reports:
        same=[s for s in cards.values() if _same_subject(r,s) and r["role"]==s["role"]]
        supports=[s for s in same if s["polarity"]==r["polarity"]]
        opposes=[s for s in same if s["polarity"]!=r["polarity"]]
        base={"report_relation_id":r["relation_id"],"role":r["role"],"polarity":r["polarity"],"source":None,"mode":"semantic_only"}
        pair=next(((s,a) for s in supports for a in s["passage_aliases"] if a in selected_aliases),None)
        selected_keys={choices.lookup[a][0] for a in selected_aliases if a in choices.lookup}
        opposed_selected=any(s["source_key"] in selected_keys for s in opposes)
        opposed_anchor_selected=any(a in selected_aliases for s in opposes for a in s["passage_aliases"])
        # When actual sources disagree, the exact selected evidence rather
        # than a whole-document conflict determines the deterministic guard.
        # Do not claim a contradiction from a separate, unselected source
        # when the paragraph has multiple candidate originals. But a direct
        # opposite relation in its only or actually selected source is a
        # valid deterministic reason to stop a false model pass.
        if opposes and not attributed and pair is None and (opposed_anchor_selected or (not supports and (opposed_selected or len(unit["source_keys"])==1))):
            raise UnsupportedEvidenceError("동일 대상의 원문 명시적 정의·목표·방법 또는 결과 관계와 반대되는 주장",code="claim_relation_contradiction",field=unit["id"])
        if pair is not None and not attributed:
            s,a=pair;p=choices.resolve(a,unit["id"])
            raw=choices.index.documents[s["source_key"]]["document_text"]
            if sha(raw[s["sentence_start"]:s["sentence_end"]])!=s["sentence_sha256"] or sha(raw[s["start"]:s["end"]])!=s["cue_sha256"]:
                raise EvidenceError("stale relation source slice")
            base["mode"]="explicit_bound"
            base["source"]={"source_key":s["source_key"],"passage_id":p.id,"relation_id":s["relation_id"],"sentence_start":s["sentence_start"],"sentence_end":s["sentence_end"],
                            "sentence_sha256":s["sentence_sha256"],"cue_start":s["start"],"cue_end":s["end"],"cue_sha256":s["cue_sha256"],
                            "subject_match_sha256":sha(_same_subject(r,s)[0]),"role":s["role"],"polarity":s["polarity"]}
        proofs.append(base)
    return proofs

def verify_relation_proofs(unit,proofs,anchors):
    rr={r["relation_id"]:r for r in report_relations(unit)}
    if not isinstance(proofs,list) or len(proofs)!=len(rr) or any(not isinstance(p,dict) for p in proofs) or {p.get("report_relation_id") for p in proofs}!=set(rr):
        raise EvidenceError("incomplete explicit relation audit")
    for proof in proofs:
        r=rr[proof["report_relation_id"]]
        if (proof.get("role"),proof.get("polarity"))!=(r["role"],r["polarity"]):raise EvidenceError("stale report relation")
        s=proof.get("source")
        if proof.get("mode")=="semantic_only":
            if s is not None:raise EvidenceError("unexpected relation proof")
            continue
        if proof.get("mode")!="explicit_bound" or not isinstance(s,dict):raise EvidenceError("missing explicit relation proof")
        p=anchors.get(s.get("passage_id"))
        if not p or s.get("source_key")!=p["source_key"] or (s.get("role"),s.get("polarity"))!=(r["role"],r["polarity"]):raise EvidenceError("wrong explicit relation source")
        coords=[s.get(k) for k in ("sentence_start","sentence_end","cue_start","cue_end")]
        if any(type(x) is not int for x in coords):raise EvidenceError("invalid relation coordinates")
        sl,sh,lo,hi=coords
        if not p["start"]<=sl<=lo<hi<=sh<=p["end"]:raise EvidenceError("relation outside original anchor")
        for k in ("sentence_sha256","cue_sha256","subject_match_sha256"):
            if not isinstance(s.get(k),str) or not re.fullmatch("[a-f0-9]{64}",s[k]):raise EvidenceError("invalid relation digest")
        if s["subject_match_sha256"] not in {sha(a) for a in r["aliases"]}:raise EvidenceError("wrong relation subject")
        if s.get("relation_id")!=_id(s["source_key"],sl,lo,hi,s["role"],s["polarity"],s["cue_sha256"]):raise EvidenceError("invalid relation ID")
    return True
