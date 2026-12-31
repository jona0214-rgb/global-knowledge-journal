"""Conservative multilingual quantity normalization for retrieved original proof.
A matching quantity is necessary evidence, not semantic entailment. No
arbitrary unit conversion, ratio-to-percent conversion or numeric rounding.
"""
from __future__ import annotations
import re
from decimal import Decimal, InvalidOperation
import unicodedata

WORDS={word:i for i,word in enumerate(("zero","one","two","three","four","five","six","seven","eight","nine","ten","eleven","twelve","thirteen","fourteen","fifteen","sixteen","seventeen","eighteen","nineteen","twenty"))}
WORD_RE="|".join(sorted(WORDS,key=len,reverse=True))
NUM=r"(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?"
# Units are explicit; 'm' is never assumed to be 'million' or a date.
UNITS={
 "%":"percent","퍼센트":"percent","percent":"percent","per cent":"percent",
 "배":"fold","fold":"fold","times":"fold",
 "년":"year","year":"year","years":"year","yr":"year","yrs":"year",
 "개월":"month","month":"month","months":"month",
 "일간":"day","일 동안":"day","day":"day","days":"day",
 "시간":"hour","hour":"hour","hours":"hour","hr":"hour","hrs":"hour",
 "분간":"minute","minute":"minute","minutes":"minute","min":"minute",
 "초간":"second","second":"second","seconds":"second","sec":"second",
 "명":"people","person":"people","persons":"people","people":"people","participants":"people","individuals":"people",
 "마리":"animals","animals":"animals",
 "mile":"mile","miles":"mile","마일":"mile",
 "square mile":"mile2","square miles":"mile2","제곱마일":"mile2",
 "km":"km","킬로미터":"km","kilometers":"km","kilometres":"km",
 "m":"m","미터":"m","meters":"m","metres":"m",
 "cm":"cm","센티미터":"cm","centimeters":"cm","centimetres":"cm",
 "mm":"mm","밀리미터":"mm","millimeters":"mm","millimetres":"mm",
 "kg":"kg","킬로그램":"kg","kilograms":"kg","mg":"mg","밀리그램":"mg","milligrams":"mg",
 "℃":"celsius","°c":"celsius","도씨":"celsius","hz":"hz",
 "ha":"ha","hectares":"ha","헥타르":"ha","acre":"acre","acres":"acre","에이커":"acre",
 "m2":"m2","m²":"m2","㎡":"m2","제곱미터":"m2","square meters":"m2","square metres":"m2",
 "km2":"km2","km²":"km2","제곱킬로미터":"km2","square kilometers":"km2","square kilometres":"km2",
 "m3":"m3","m³":"m3","㎥":"m3","세제곱미터":"m3","cubic meters":"m3","cubic metres":"m3",
 "ka":"ka","kya":"ka","thousand years":"ka"
}
# Korean unit endings may attach directly to grammar, e.g. '2년간'/'2.5배로'.
unit_patterns=[]
for unit in sorted(UNITS,key=len,reverse=True):
    suffix=r"(?![a-z0-9])" if re.match(r"^[a-z]",unit) else ""
    unit_patterns.append(re.escape(unit)+suffix)
QUANTITY=re.compile(r"(?<![a-z0-9.,])(?P<num>"+NUM+"|"+WORD_RE+r")\s*[-–]?\s*(?P<unit>"+"|".join(unit_patterns)+r")",re.I)
# Date-like years may appear without 'year' in English publications.
DATE=re.compile(r"(?<![\d.])(?:1[0-9]{3}|20[0-9]{2}|2100)(?!\d|\.\d)")
KOREAN_SCALE=re.compile(r"(?<![\d.])(?:(?P<man>\d+)만\s*)?(?:(?P<cheon>\d+)천\s*)?년\s*(?:전|경)")
def canon(value):
    try:
        d=Decimal(str(value).replace(",",""))
        if not d.is_finite():return str(value)
        return format(d.normalize(),"f")
    except InvalidOperation:return str(value)

def _normalized(text):
    return unicodedata.normalize("NFKC",str(text)).casefold()

def quantities(text):
    """Return exact (kind,value) units, including two-year/2년 and 2.5-fold/2.5배.
    Bare integers are not treated as a duration or ratio.
    """
    text=_normalized(text)
    out=set()
    for m in QUANTITY.finditer(text):
        word=m["num"].casefold();n=canon(WORDS.get(word,word));u=UNITS[m["unit"].casefold()]
        if u=="year" and n.isdigit() and 1000<=int(n)<=2100 and not re.match(r"\s*(?:전|ago|before)",text[m.end():],re.I):
            u="calendar_year"
        if u=="ka":u="year";n=canon(Decimal(n)*1000)
        out.add((u,n))
    for m in KOREAN_SCALE.finditer(text):
        if m["man"] or m["cheon"]:
            out.add(("year",str(int(m["man"] or 0)*10000+int(m["cheon"] or 0)*1000)))
    return out

def supported_quantities(text):
    """Originals often state calendar dates as bare 2012, 2016, etc.
    Don't let a differently typed explicit quantity masquerade as a date.
    """
    return {(o["kind"],o["value"]) for o in quantity_occurrences(text,include_bare_dates=True)}


def missing_quantities(assertion,passages):
    observed=set()
    for passage in passages:observed.update(supported_quantities(passage))
    return quantities(assertion)-observed


def quantity_occurrences(text, *, include_bare_dates=False):
    """Return every distinct typed numeric occurrence, with raw-text offsets.
    Normalization can expand a single character (㎡, ㎥, fullwidth digits);
    indexes therefore refer to the unnormalized original, not NFKC text.
    """
    raw=str(text)
    chunks=[];positions=[]
    # Keep combining marks with their base. Normalizing the group preserves
    # accents while retaining the exact raw character range.
    i=0
    while i<len(raw):
        j=i+1
        while j<len(raw) and unicodedata.combining(raw[j]):j+=1
        chunk=_normalized(raw[i:j]);chunks.append(chunk)
        positions.extend([(i,j)]*len(chunk));i=j
    norm="".join(chunks);matches=[]
    def add(m,kind,value):
        start=positions[m.start()][0];end=positions[m.end()-1][1]
        matches.append({"kind":kind,"value":value,"start":start,"end":end})
    for m in QUANTITY.finditer(norm):
        word=m["num"].casefold();n=canon(WORDS.get(word,word));u=UNITS[m["unit"].casefold()]
        if u=="year" and n.isdigit() and 1000<=int(n)<=2100 and not re.match(r"\s*(?:전|ago|before)",norm[m.end():],re.I):
            u="calendar_year"
        if u=="ka":u="year";n=canon(Decimal(n)*1000)
        add(m,u,n)
    for m in KOREAN_SCALE.finditer(norm):
        if m["man"] or m["cheon"]:
            add(m,"year",str(int(m["man"] or 0)*10000+int(m["cheon"] or 0)*1000))
    if include_bare_dates:
        for m in DATE.finditer(norm):
            start=positions[m.start()][0];end=positions[m.end()-1][1]
            if not any(a["start"]<end and a["end"]>start for a in matches):
                add(m,"calendar_year",m.group())
    return sorted(matches,key=lambda a:(a["start"],a["end"],a["kind"],a["value"]))
