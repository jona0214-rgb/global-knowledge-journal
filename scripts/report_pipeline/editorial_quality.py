"""Non-gating Korean editorial diagnostics. No API calls or factual verification."""
from collections import Counter
import math
import re
import statistics

CONNECTIVES = ("이러한", "따라서", "이를 통해", "이에 따라", "이로 인해")
FORMULAIC = ("본 리포트", "우리는 일상에서", "체계적으로 탐구", "중요한 역할을", "핵심 요소로")
SENTENCE_BREAK = re.compile(r"(?<=[.!?。！？])\s+")
HANGUL = re.compile(r"[가-힣]")
NUMBER = re.compile(r"(?<!\d)\d+(?:[.,]\d+)*(?:\s*[%％])?")
def sentences(text):
    # Approximation: punctuation + whitespace, not a Korean morphological analyzer.
    return [part.strip() for part in SENTENCE_BREAK.split(text.strip()) if part.strip()]

def body_paragraphs(report, section_ids=None):
    return [p.strip() for s in report.get("sections", [])
            if section_ids is None or s["id"] in section_ids
            for p in s.get("body", []) if isinstance(p, str) and p.strip()]

def diagnostics(paragraphs):
    paragraphs = list(paragraphs)
    texts = [s for p in paragraphs for s in sentences(p)]
    lengths = sorted(len(s) for s in texts)
    joined = "\n".join(paragraphs)
    n = len(texts)
    normalized = [re.sub(r"[^\w]", "", s).casefold() for s in texts]
    counts = Counter(s for s in normalized if len(s) >= 20)
    connective = {w: joined.count(w) for w in CONNECTIVES}
    formulaic = {w: joined.count(w) for w in FORMULAIC}
    return {
        "paragraphs": len(paragraphs), "body_chars": sum(map(len, paragraphs)),
        "sentences_approx": n, "mean_sentence_chars": round(statistics.mean(lengths), 2) if n else None,
        "median_sentence_chars": statistics.median(lengths) if n else None,
        "p90_sentence_chars": lengths[math.ceil(.9*n)-1] if n else None,
        "long_sentence_share_gt80": round(sum(v > 80 for v in lengths)/n, 4) if n else None,
        "connective_counts": connective,
        "connectives_per_100_sentences": round(100*sum(connective.values())/n, 2) if n else None,
        "formulaic_counts": formulaic,
        "formulaic_per_100_sentences": round(100*sum(formulaic.values())/n, 2) if n else None,
        "exact_repeat_sentences": sum(v-1 for v in counts.values()),
        "hangul_chars": len(HANGUL.findall(joined)),
    }

def numeric_tokens(paragraphs):
    return Counter(t.replace(" ", "") for p in paragraphs for t in NUMBER.findall(p))

def compare(before, after):
    a, b = diagnostics(before), diagnostics(after)
    return {"A": a, "B": b, "body_char_ratio": round(b["body_chars"]/a["body_chars"], 4) if a["body_chars"] else None,
            "numeric_tokens_added": dict(numeric_tokens(after)-numeric_tokens(before)),
            "numeric_tokens_removed": dict(numeric_tokens(before)-numeric_tokens(after)),
            "delta": {k: round(b[k]-a[k], 4) for k in (
                "mean_sentence_chars", "p90_sentence_chars", "long_sentence_share_gt80",
                "connectives_per_100_sentences", "formulaic_per_100_sentences")
                if a[k] is not None and b[k] is not None},
            "warning": "Diagnostics are not comprehension, factual fidelity, or professional-quality scores."}

def apply_copyedit(report, revision):
    """Accept only narrative fields, never change metadata/source references or numbers.
    Semantic preservation is NOT established: caller must run final evidence review.
    """
    from copy import deepcopy
    if not isinstance(revision, dict) or set(revision) != {"abstract","sections"}:
        raise ValueError("Editorial revision must contain abstract and sections only")
    if not isinstance(revision["abstract"], str) or not revision["abstract"].strip():
        raise ValueError("Invalid editorial abstract")
    sections=revision["sections"]
    if not isinstance(sections, dict) or set(sections) != {s["id"] for s in report["sections"]}:
        raise ValueError("Editorial revision must preserve all section IDs")
    if numeric_tokens([revision["abstract"]]) != numeric_tokens([report["abstract"]]):
        raise ValueError("Editorial abstract numeric tokens changed")
    result=deepcopy(report)
    result["abstract"]=revision["abstract"]
    for s in result["sections"]:
        body=sections[s["id"]]
        if not isinstance(body,list) or not body or not all(isinstance(p,str) and p.strip() for p in body):
            raise ValueError(f"Invalid editorial section {s['id']}")
        if numeric_tokens(body) != numeric_tokens(s["body"]):
            raise ValueError(f"Editorial section {s['id']} numeric tokens changed")
        s["body"]=body
    # Stale verification records from a previous text must not be reused.
    result.pop("claim_citations",None)
    return result
