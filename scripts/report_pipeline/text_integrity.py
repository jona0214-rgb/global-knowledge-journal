"""Strict, bounded original-document decoding and conservative script identification."""
from __future__ import annotations

import codecs
import re
import unicodedata

META_CHARSET = re.compile(rb"<meta\b[^>]{0,1024}?\bcharset\s*=\s*['\"]?([A-Za-z0-9_.-]{1,40})", re.I)
ALLOWED = {"utf-8", "utf-8-sig", "utf-16", "utf-16-le", "utf-16-be", "cp949", "euc_kr",
           "shift_jis", "cp932", "euc_jp", "gb18030", "gbk", "big5", "big5hkscs",
           "iso8859-1", "cp1252", "iso8859-2", "iso8859-5", "cp1251", "ascii"}
HANGUL = re.compile(r"[\u1100-\u11ff\u3130-\u318f\uac00-\ud7a3]")
KANA = re.compile(r"[\u3040-\u30ff]")
HAN = re.compile(r"[\u3400-\u9fff\uf900-\ufaff]")
LATIN = re.compile(r"[A-Za-z\u00c0-\u024f]")
MOJIBAKE = re.compile(r"(?:Ã[\u0080-\u00bf]|Â[\u0080-\u00bf]|â[\u0080-\u00bf]|ï¿½)")
LANG = re.compile(r"^[a-z]{2,3}(?:[-_][a-z0-9]{2,8}){0,3}$", re.I)


def usable_text(value):
    """Reject undecodable/replacement characters rather than storing damaged metadata."""
    return (isinstance(value, str) and bool(value.strip()) and "\ufffd" not in value
            and not any(unicodedata.category(c) in {"Cc", "Cs"} for c in value)
            and not MOJIBAKE.search(value))


def _codec(label):
    try:
        name = codecs.lookup(label).name
    except (LookupError, TypeError):
        return ""
    return name if name in ALLOWED else ""


def decode_html(data, http_charset=None):
    """Use explicit BOM/header/meta first, strict decode only; no lossy replacement.
    If header is a common Latin-1 default, prioritize explicit HTML declaration or
    valid UTF-8. Undeclared CP949 is only a last-resort strong Hangul heuristic.
    """
    declared = [_codec(m.group(1).decode("ascii")) for m in META_CHARSET.finditer(data[:8192])]
    header = _codec(http_charset) if http_charset else ""
    if data.startswith(codecs.BOM_UTF8):
        order = ["utf-8-sig"]
    elif data.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
        order = ["utf-16"]
    else:
        order = ([header]+declared+["utf-8"] if header and header not in {"iso8859-1", "cp1252"}
                 else declared+["utf-8", header])
        order += ["cp949", "euc_kr"]
    for codec in dict.fromkeys(x for x in order if x):
        try:
            result = data.decode(codec, errors="strict")
        except UnicodeError:
            continue
        if "\x00" in result or "\ufffd" in result or MOJIBAKE.search(result):
            continue
        if codec in {"cp949", "euc_kr"} and codec not in declared and codec != header:
            content = re.sub(r"<[^>]*>", " ", result)
            letters = sum(c.isalpha() for c in content)
            if len(HANGUL.findall(content)) < 10 or len(HANGUL.findall(content))/max(1,letters)<0.25:
                continue
        return result, codec
    raise ValueError("document encoding not verifiable")


def script_group(text, declared=""):
    """Language diversity is an observable routing heuristic, not a proof of language.
    Never infer it from host country or translated search labels.
    """
    text = str(text or "")
    letters = sum(c.isalpha() for c in text)
    if letters < 15:
        return "und"
    counts = {k:len(p.findall(text))/letters for k,p in
              (("ko",HANGUL),("kana",KANA),("han",HAN),("latin",LATIN))}
    if counts["ko"] >= .25:
        return "ko"
    if counts["kana"] >= .08:
        return "ja"
    if counts["han"] >= .25:
        return "zh" if str(declared).lower().startswith("zh") else "han"
    if counts["latin"] >= .75 and counts["ko"]<.05:
        lang = str(declared).strip().lower()
        return lang.split("-")[0].split("_")[0] if LANG.fullmatch(lang) and lang.split("-")[0] in {"en","fr","de","es","pt","it","nl","sv","no","da","fi","pl","cs","ro","tr","vi","id","ms","hu"} else "latin"
    if counts["ko"]<.05 and letters>=40 and counts["latin"]<.5 and counts["han"]<.15:
        return "other"
    return "mixed"


def source_language_group(doc):
    meta = doc.get("document_metadata", {})
    values = meta.get("html_language", [])
    declared = next(iter(values), "") if isinstance(values,list) else ""
    doi_language = doc.get("doi_check",{}).get("language","")
    return script_group(doc.get("document_text",""), declared or doi_language)


def foreign_group(group):
    return group not in {"ko","mixed","und"}
