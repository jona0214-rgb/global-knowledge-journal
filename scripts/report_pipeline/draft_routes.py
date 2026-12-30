"""Untrusted writer-proposed evidence routing, not claim approval."""
from __future__ import annotations
import copy
import json
import re
from .claim_evidence import collect_units, digest, measurements, percentage_literals
from .passage_index import strict_object, ReviewResponseError


def group_signature(units):
    return digest(json.dumps(units,ensure_ascii=False,sort_keys=True))


def groups_for(report):
    groups={}
    for u in collect_units(report):
        groups.setdefault(u["group"],[]).append(u)
    return groups


def wire_schema(choices):
    return {"type":"array","items":strict_object({
        "group_id":{"type":"string"},"passage_ids":{"type":"array","items":choices.options()}})}


def alias_plan(plan,choices):
    lookup={pid:alias for alias,(_,pid) in choices.lookup.items()}
    out=copy.deepcopy(plan)
    for field,row in out.get("fields",{}).items():
        for link in row.get("anchors",[]):
            link["passage_id"]=lookup[link["passage_id"]]
    for row in out.get("source_usage",{}).values():
        row["passage_ids"]=[lookup[pid] for pid in row["passage_ids"]]
    return out


def decode_routes(report,rows,choices):
    """Accept only existing groups and original aliases shown to the writer.
    Flow edges+caption must all be mapped before narrowing the whole flow unit."""
    groups=groups_for(report);valid={};bad=0;seen=set()
    flow=report.get("flow_diagram",{})
    edge_ids={f"flow.edge.{i}" for i in range(max(0,len(flow.get("steps",[]))-1))}
    flow_targets=edge_ids|({"flow.caption"} if flow.get("caption") else set())
    if not isinstance(rows,list):rows=[]
    for row in rows[:400]:
        try:
            if not isinstance(row,dict) or set(row)!={"group_id","passage_ids"}:raise ValueError("invalid shape")
            gid=row["group_id"]; ids=row["passage_ids"]
            if not isinstance(gid,str) or not isinstance(ids,list):raise ValueError("invalid type")
            if gid in seen:
                valid.pop(gid,None);raise ValueError("duplicate")
            seen.add(gid)
            target="flow" if gid in flow_targets else gid
            if target not in groups or (target=="flow" and gid=="flow") or not 1<=len(ids)<=8:
                raise ValueError("invalid target")
            allowed=set(groups[target][0]["source_keys"])
            refs=[choices.resolve(a,gid) for a in ids]
            if any(p.source_key not in allowed for p in refs):raise ValueError("source scope")
            valid[gid]=list(dict.fromkeys(p.id for p in refs))
        except (KeyError,TypeError,ValueError,ReviewResponseError):
            bad+=1
    result={}
    for gid,ids in valid.items():
        if gid in flow_targets:continue
        result[gid]={"signature":group_signature(groups[gid]),"passage_ids":ids}
    if edge_ids and flow_targets <= set(valid) and "flow" in groups:
        result["flow"]={"signature":group_signature(groups["flow"]),
                        "passage_ids":list(dict.fromkeys(pid for gid in sorted(flow_targets) for pid in valid[gid]))}
    print("Draft route preflight: "+json.dumps({"groups":len(groups),"routed":len(result),"invalid":bad,
          "flow_links":len(edge_ids),"flow_complete":bool("flow" in result)}))
    return result


def route_units(units, routes, index):
    groups={}
    for u in units:groups.setdefault(u["group"],[]).append(u)
    answer=[]
    for u in units:
        route=routes.get(u["group"],{})
        if route.get("signature")!=group_signature(groups[u["group"]]):
            answer.append(u);continue
        refs=[]
        for pid in route.get("passage_ids",[]):
            key=pid.split(".",1)[0]
            if key not in u["source_keys"]:continue
            try:refs.append(index.resolve(key,pid))
            except ReviewResponseError:continue
        keys=sorted({p.source_key for p in refs})
        candidate={**u,"source_keys":keys,"route_passage_ids":[p.id for p in refs]} if keys else u
        if keys and (measurements(u["text"]) or percentage_literals(u["text"])):
            from .claim_review_contract import numeric_candidate_ids
            # A numeric route without literal evidence is not accepted as
            # a restricted scope. Fall back to all originally assigned sources.
            if not numeric_candidate_ids(index,candidate):
                candidate=u
        answer.append(candidate)
    return answer
