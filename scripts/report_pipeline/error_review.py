"""Save a reader-only failure draft, separate from publishable reports.

No original source documents, model messages, evidence routes, raw exceptions or
credentials are copied. The snapshot remains runner-local until a failed main
operation uploads the explicitly labelled review artifact.
"""
from html import escape
from pathlib import Path
from urllib.parse import urlsplit
import os
import re
import tempfile
import json

SECRET = re.compile(r"(?i)(?:sk-(?:proj-)?[\w-]{12,}|gh[pousr]_[\w]{12,}|github_pat_[\w_]{12,}|(?:api[_ -]?key|password|authorization|access[_ -]?token)\s*[:=]\s*[^\s,;]+|https?://[^\s<>]+)")
def text(value):
    if not isinstance(value,str):return ""
    return escape(SECRET.sub("[보안상 생략]",value)[:24000])

def rows(value):
    return value if isinstance(value,list) else []

def mapping(value):
    return value if isinstance(value,dict) else {}

def source_url(value):
    # Don't expose query parameters, fragment, userinfo or non-public hosts.
    if not isinstance(value,str) or SECRET.search(value) is None:return ""
    try:p=urlsplit(value)
    except ValueError:return ""
    if p.scheme!="https" or not p.hostname or p.username or p.password or p.query or p.fragment or not re.fullmatch(r"[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}",p.hostname):return ""
    if re.search(r"(?i)(?:sk-[\w-]{12,}|ghp_[\w]{12,}|github_pat_[\w_]{12,})",p.path):return ""
    return escape(value)

def para(value):
    return f"<p>{text(value)}</p>" if isinstance(value,str) else ""

def heading(value,level=2):
    return f"<h{level}>{text(value)}</h{level}>"

def group(items,keys):
    return "".join("".join(para(mapping(item).get(k)) for k in keys) if isinstance(item,dict) else para(item) for item in rows(items))

def body(report):
    r=mapping(report)
    out=[heading(r.get("title"),1),para(r.get("subtitle")),para(r.get("date")),
         para(mapping(r.get("category")).get("main")),para(r.get("difficulty")),para(r.get("estimated_reading_time")),
         para(" · ".join(k for k in rows(r.get("keywords")) if isinstance(k,str))),
         heading("개요")]
    abstract=r.get("abstract")
    out.extend(para(x) for x in (abstract if isinstance(abstract,list) else [abstract]))
    out.append(para(mapping(r.get("summary_note")).get("body")))
    q=mapping(r.get("quotation"))
    if q:
        out.extend([heading("인용·첨언 (검증 미완료)"),para(q.get("quote")),para(q.get("korean_translation")),
                    para(q.get("attribution")),para(q.get("source_title"))])
    for section in rows(r.get("sections")):
        s=mapping(section)
        out.extend([heading(s.get("label")),heading(s.get("title"),3)])
        out.extend(para(x) for x in rows(s.get("body")))
        out.append(para("연결된 출처: "+", ".join(x for x in rows(s.get("source_keys")) if isinstance(x,str))))
    term=mapping(r.get("term_box"))
    if term:out.extend([heading(term.get("title")),group(term.get("items"),("term","description"))])
    flow=mapping(r.get("flow_diagram"))
    if flow:out.extend([heading(flow.get("title")),para(" → ".join(x for x in rows(flow.get("steps")) if isinstance(x,str))),para(flow.get("caption"))])
    for table in rows(r.get("tables")):
        t=mapping(table)
        out.extend([heading(t.get("title")),"<div class='scroll'><table><thead><tr>",
                    "".join("<th>"+text(x)+"</th>" for x in rows(t.get("headers"))),"</tr></thead><tbody>"])
        out.extend("<tr>"+"".join("<td>"+text(x)+"</td>" for x in rows(row))+"</tr>" for row in rows(t.get("rows")))
        out.extend(["</tbody></table></div>",para(t.get("caption"))])
    out.extend([heading("핵심 정리"),group(r.get("takeaways"),("title","body")),
                heading("더 읽을거리"),group(r.get("further_reading"),("title","author","reason","body")),heading("출처 (초안 기재 정보)")])
    for i,source in enumerate(rows(r.get("sources")),1):
        s=mapping(source);url=source_url(s.get("url"))
        out.extend([heading("["+str(i)+"]",3),para(s.get("publisher")),para(s.get("title")),para(s.get("used_for"))])
        if url:out.append("<p>"+url+"</p>")
    return "".join(out)

def atomic(path,content):
    path.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.NamedTemporaryFile("w",encoding="utf-8",dir=path.parent,delete=False) as f:
        f.write(content);tmp=Path(f.name)
    tmp.replace(path)

def checkpoint(report,phase):
    root=os.getenv("REPORT_ERROR_REVIEW_DIR","")
    if not root or not isinstance(report,dict):return
    if not report.get("title") or not report.get("sections"):return
    try:
        claims={}
        try:
            from .claim_evidence import collect_units
            claims={u["id"]:text(u["text"]) for u in collect_units(report)}
        except Exception:
            pass  # structurally incomplete drafts can still be reviewed
        atomic(Path(root)/"snapshot.json",json.dumps({"phase":phase,"body":body(report),"claims":claims},ensure_ascii=False))
    except Exception as exc:
        print("Error draft checkpoint unavailable:",type(exc).__name__)
        # Never alter the generation decision because of a review snapshot.

def finalize_review(root,operation):
    root=Path(root)
    if operation.get("status") not in {"failed","cancelled","timed_out"}:return False
    snapshot={}
    try:snapshot=json.loads((root/"snapshot.json").read_text(encoding="utf-8"))
    except (OSError,ValueError):pass
    # Source safety: this HTML is generated by checkpoint(), never a raw model response.
    content=snapshot.get("body","")
    fields=[("실행 ID",operation.get("run_id")),("대상일",operation.get("selected_date")),
            ("실패 단계",operation.get("failure_stage")),("실패 코드",operation.get("reason_code")),
            ("검증 위치",operation.get("failure_field")),("중단 결정(KST)",operation.get("decision_at_kst")),
            ("초안 저장 단계",snapshot.get("phase"))]
    tokens=mapping(mapping(operation.get("api_usage")).get("totals")).get("total_tokens")
    if type(tokens) is int:fields.append(("API 토큰",str(tokens)))
    quality=mapping(operation.get("source_quality"))
    collection=mapping(mapping(quality.get("metrics")).get("collection"))
    diversity=mapping(mapping(quality.get("metrics")).get("language_diversity"))
    for key,label in (("attempted","후보 URL"),("readable","읽은 원문"),("eligible","적격 원문"),("selected","사용 출처")):
        if type(collection.get(key)) is int:fields.append((label,str(collection[key])))
    if diversity:
        fields.append(("언어 다양성(참고 지표, 실패 판정 제외)",f"한국어 {diversity.get('korean','미확인')} / 외국어 {diversity.get('foreign','미확인')} / 미분류 {diversity.get('unknown','미확인')}"))
    for issue in rows(operation.get("failure_issues"))[:32]:
        if not isinstance(issue,dict):continue
        fields.append(("검증 상세", " · ".join(str(issue.get(k) or "") for k in ("field","code","classification","source_key"))))
    for stage,stats in mapping(mapping(operation.get("api_usage")).get("stages")).items():
        if isinstance(stats,dict) and type(stats.get("total_tokens")) is int:fields.append(("단계 토큰 "+stage,str(stats["total_tokens"])))
    details="".join("<dt>"+escape(k)+"</dt><dd>"+(text(str(v)) if v else "미확인")+"</dd>" for k,v in fields)
    claim=mapping(snapshot.get("claims")).get(operation.get("failure_field"))
    if isinstance(claim,str) and claim:
        details+="<dt>실패 위치에 해당하는 초안 문장 (미검증)</dt><dd>"+claim+"</dd>"
    if not content:content="<p>초안 미생성 또는 보존되지 않음. 원문을 재구성하지 않았습니다.</p>"
    html='''<!doctype html><html lang="ko"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><meta name="robots" content="noindex,nofollow"><meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'"><title>오류 리포트 — 비발행 검토본</title><style>body{font:16px/1.7 system-ui,sans-serif;max-width:900px;margin:30px auto;padding:0 20px;color:#222}header{background:#fff0e8;border:2px solid #9b350e;padding:18px}dt{font-weight:bold}dd{margin:0 0 8px}table{border-collapse:collapse;width:100%}td,th{padding:8px;border:1px solid #bbb;text-align:left}.scroll{overflow:auto}h2{margin-top:30px}</style></head><body><header><h1>오류 리포트 · 비발행 검토 전용</h1><p>발행 절차가 완료되지 않은 검토용 사본입니다. 사실 검증이 완료되지 않았을 수 있으며 잘못된 사실, 인용 또는 수치가 포함될 수 있습니다. 정식 Journal 발행본이 아니며 참고·인용하지 마십시오.</p><dl>'''+details+"</dl></header>"+content+"</body></html>"
    atomic(root/"error-review.html",html)
    return bool(snapshot.get("body"))

def checkpoint_staged(root,ref,dates):
    import subprocess
    from .operation_log import valid_date
    if not re.fullmatch(r"[0-9a-f]{40}",ref):raise ValueError("invalid staging revision")
    days={x for x in dates if valid_date(x)}
    def read(path):
        raw=subprocess.check_output(["git","show",f"{ref}:{path}"],timeout=15)
        if len(raw)>4*1024*1024:raise ValueError("staged report too large")
        return json.loads(raw)
    contents=[]
    for row in read("public/reports.json"):
        path=row.get("html_path","")
        if row.get("date") not in days or row.get("status")!="published_api":continue
        if not re.fullmatch(r"outputs/[^/\x00]+_Report\.html",path) or not path.startswith("outputs/"+row["date"].replace("-","")+"_"):continue
        report=read(path[:-5]+".json")
        if report.get("date")!=row["date"]:continue
        contents.append(body(report))
    if contents:
        atomic(Path(root)/"snapshot.json",json.dumps({"phase":"publication_staged","body":"<hr>".join(contents)},ensure_ascii=False))

if __name__=="__main__":
    import sys
    if sys.argv[1]=="staged":
        checkpoint_staged(sys.argv[2],sys.argv[3],sys.argv[4:])
    else:
        finalize_review(sys.argv[1],json.loads(Path(sys.argv[2]).read_text(encoding="utf-8")))
