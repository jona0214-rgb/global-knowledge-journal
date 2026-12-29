"""Conservative body-only near-duplicate screen, no model or extra retrieval."""
import re
import unicodedata

MIN_SIZE=650
NGRAM=12
SIMILARITY=0.90

def text_fingerprint(text):
    compact=re.sub(r"[^\w]","",unicodedata.normalize("NFKC",text).casefold())
    if len(compact)<MIN_SIZE:return (0,set())
    grams={compact[i:i+NGRAM] for i in range(len(compact)-NGRAM+1)}
    if len(grams)<80:return (0,set())
    return len(compact),grams

def near_duplicate(a,b):
    n,x=a;m,y=b
    if not n or not m or min(n,m)/max(n,m)<0.8:return False
    return len(x&y)/len(x|y)>=SIMILARITY
