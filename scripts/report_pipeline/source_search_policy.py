"""Bounded case-first search routing; leads are not qualified evidence."""
from __future__ import annotations

import re
from collections import Counter
from .text_integrity import source_language_group, foreign_group, script_group, usable_text

MAX_HOSTED_RESPONSES = 2
MAX_TOOL_CALLS_PER_RESPONSE = 3
FIRST_CASE_URLS = 8
MAX_RETRIEVALS = 36

CATEGORY_CASES = {
    "자연·환경·지리": "restoration, field observation, conservation intervention, documented site / 복원·현장 관측·보전사업",
    "생명·건강": "observational study, trial, official clinical/public-health record / 관측 연구·보건 사례",
    "기술·공학": "deployed project, engineering investigation, documented operational outcome / 실증 사업·현장 기록",
    "경제·경영": "policy implementation, named enterprise or market event / 정책 시행·기업 사례",
    "역사·문화": "specific event, archive, artifact or documented historical episode / 사건·사료·유물",
    "인문·철학": "documented debate, intellectual episode, primary treatise or application / 실제 논쟁·저술·적용",
    "사회·정치·법": "court ruling, social intervention, institution or documented policy case / 판결·제도·사회 사례",
    "과학·수학": "named experiment, observation, discovery or documented application / 실험·관측·발견·응용",
    "예술·디자인": "named artwork, actual built architecture, building design/operating records, exhibition, material investigation / 작품·실제 건축물·설계 및 운영 기록·전시",
    "언어·미디어·지식": "documented language usage, media event, archival or knowledge project / 언어 사용·미디어 사건·기록",
}
CASE_CUES = re.compile(r"\b(?:restoration|monitoring|case study|field study|project|trial|implementation|investigation|survey|observed|archive|exhibition|case report|architecture|building|museum|design|construction|artifact|collection|ruling|implementation)\b|복원|사업|현장|관측|실증|사례|조사|프로젝트|개최|수행|건축|건립|개관|준공|운영|전시|소장|설계|시행|판결|기록|記録|事例|調査",re.I)


def search_phase(qualified_count, case_ready, round_index):
    if case_ready:
        return "context_gaps"
    if round_index == 0 or qualified_count >= 6:
        return "case_discovery" if round_index == 0 else "case_only"
    return "case_and_context"


def case_type(category):
    return CATEGORY_CASES.get(category, "named event, project, study, primary record or attributable reporting / 구체적 사건·기록·실증")


def case_lead_title(value):
    """Title from actual citation or verified original, never an invented URL.
    Used as a query lead only; generic context is not promoted to evidence.
    """
    if not isinstance(value,str):
        return ""
    value=" ".join(value.split())[:150]
    if not usable_text(value) or not CASE_CUES.search(value) or re.search(r"https?://|@|[<>\x00]",value):
        return ""
    return value


def language_counts(documents):
    return dict(Counter(source_language_group(doc) for doc in documents))


def choose_context_with_language(selected, case, count=6):
    """Preserve the verified case; improve language mix only among qualified originals.
    Prefer at least one Korean and one foreign-language original when both exist.
    Never force a quota, accept an ineligible source, or change evidence roles.
    """
    chosen=list(case)
    rest=[d for d in selected if d not in case]
    for desired in ("foreign","ko"):
        def matches(d):
            group=source_language_group(d)
            return foreign_group(group) if desired=="foreign" else group=="ko"
        if len(chosen)<count and not any(matches(d) for d in chosen):
            found=next((d for d in rest if matches(d)),None)
            if found is not None:
                chosen.append(found)
                rest.remove(found)
    return chosen+rest[:max(0,count-len(chosen))]

def prioritize_languages(candidates, limit):
    """Reserve candidate slots for both scripts when actual citation titles allow it.
    This only orders retrieval; original language is checked after retrieval.
    """
    ordered=list(candidates)
    first=ordered[:limit]
    for want in ("foreign","ko"):
        def match(c):
            group=script_group(c.get("title",""))
            return (foreign_group(group) if want=="foreign" else group=="ko")
        if not any(match(c) for c in first):
            found=next((c for c in ordered[limit:] if match(c)),None)
            if found and first:
                # Keep the highest-ranked case leads, replace a trailing slot.
                indices=[i for i in range(len(first)-1,-1,-1)
                         if (found.get("case_hint") or not first[i].get("case_hint")) and (sum(script_group(x.get("title",""))==script_group(first[i].get("title","")) for x in first)>1
                         or script_group(first[i].get("title","")) in {"und","mixed"})]
                if indices:
                    idx=next((i for i in indices if not first[i].get("case_hint")),indices[0])
                    first[idx]=found
    return first+[c for c in ordered if c not in first]
