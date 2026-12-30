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
    # Measurement inventory is separately rendered with request-local IDs.
    out.pop("source_measurements",None)
    for field,row in out.get("fields",{}).items():
        for link in row.get("anchors",[]):
            link["passage_id"]=lookup[link["passage_id"]]
    for row in out.get("source_usage",{}).values():
        row["passage_ids"]=[lookup[pid] for pid in row["passage_ids"]]
    if "source_fact_cards" in out:
        from .source_fact_cards import alias_cards
        out["source_fact_cards"]=alias_cards(out["source_fact_cards"],choices)
    return out


def decode_routes(report,rows,choices):
    """Accept only existing groups and original aliases shown to the writer.
    Flow edges+caption must all be mapped before narrowing the whole flow unit."""
    from collections import Counter
    groups=groups_for(report);valid={};reasons=Counter();seen=set()
    flow=report.get("flow_diagram",{})
    edge_ids={f"flow.edge.{i}" for i in range(max(0,len(flow.get("steps",[]))-1))}
    flow_targets=edge_ids|({"flow.caption"} if flow.get("caption") else set())
    expected={gid for gid in groups if gid.startswith("section.") or
              (gid.startswith("table.") and gid.rsplit(".",1)[-1].isdigit()) or
              gid in {"abstract.0","summary_note"}}|flow_targets
    if not isinstance(rows,list):rows=[];reasons["invalid_list"]+=1
    for row in rows[:400]:
        try:
            if not isinstance(row,dict) or set(row)!={"group_id","passage_ids"}:raise ValueError("invalid_shape")
            gid=row["group_id"]; ids=row["passage_ids"]
            if not isinstance(gid,str) or not isinstance(ids,list):raise ValueError("invalid_type")
            if gid in seen:
                valid.pop(gid,None);raise ValueError("duplicate_target")
            seen.add(gid)
            target="flow" if gid in flow_targets else gid
            if target not in groups or (target=="flow" and gid=="flow"):raise ValueError("unknown_target")
            if not ids:reasons["no_hint"]+=1;continue
            allowed=set(groups[target][0]["source_keys"])
            refs=resolve_refs(choices,ids,allowed,gid,maximum=MAX_EMBEDDED_REFS)
            valid[gid]=refs
        except ReviewResponseError as exc:reasons[exc.code]+=1
        except (KeyError,TypeError):reasons["invalid_shape"]+=1
        except ValueError as exc:reasons[str(exc) if str(exc) in {"invalid_shape","invalid_type","duplicate_target","unknown_target"} else "invalid_value"]+=1
    result={}
    for gid,ids in valid.items():
        if gid in flow_targets:continue
        result[gid]={"signature":group_signature(groups[gid]),"passage_ids":ids}
    if edge_ids and flow_targets <= set(valid) and "flow" in groups:
        result["flow"]={"signature":group_signature(groups["flow"]),
                        "passage_ids":list(dict.fromkeys(pid for gid in sorted(flow_targets) for pid in valid[gid]))}
    valid_count=len(expected & set(valid))
    invalid=sum(v for k,v in reasons.items() if k!="no_hint")
    print("Draft route preflight: "+json.dumps({"groups":len(groups),"eligible_targets":len(expected),
          "valid_targets":valid_count,"routed":len(result),"invalid":invalid,"reason_counts":dict(reasons),
          "missing_targets":len(expected-seen),"coverage_pct":round(100*valid_count/len(expected),1) if expected else 0,
          "flow_links":len(edge_ids),"flow_complete":bool("flow" in result)}))
    return result


def route_units(units, routes, index):
    groups={}
    for u in units:groups.setdefault(u["group"],[]).append(u)
    answer=[];stale=set();missing_numeric=set()
    for u in units:
        route=routes.get(u["group"],{})
        if route.get("signature")!=group_signature(groups[u["group"]]):
            if route:stale.add(u["group"])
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
                missing_numeric.add(u["group"])
        answer.append(candidate)
    print("Draft route usage: "+json.dumps({"stale_groups":len(stale),"numeric_scope_fallback_groups":len(missing_numeric)}))
    return answer


MAX_EMBEDDED_REFS=4

def references_schema(choices,keys=None):
    return {"type":"array","maxItems":MAX_EMBEDDED_REFS,"items":choices.options(keys)}


def embedded_text_schema(value,choices,keys=None,*,field="text",refs="passage_ids"):
    return strict_object({field:copy.deepcopy(value),refs:references_schema(choices,keys)})


def embed_writer_schema(schema,choices):
    """Wire-only objects own their evidence next to the content. Code, not AI,
    creates group IDs from the actual parsed array positions."""
    props=schema["properties"]
    for section in props.get("sections",{}).get("properties",{}).values():
        body=section["properties"]["body"]
        body["items"]=embedded_text_schema(body["items"],choices)
    if "tables" in props:
        rows=props["tables"]["items"]["properties"]["rows"]
        rows["items"]=embedded_text_schema(rows["items"],choices,field="cells")
    if "flow_diagram" in props:
        flow=props["flow_diagram"]["properties"]
        steps=flow["steps"]
        steps["items"]=embedded_text_schema(steps["items"],choices,refs="incoming_passage_ids")
        flow["caption"]=embedded_text_schema(flow["caption"],choices)
    if "abstract" in props:
        props["abstract"]=embedded_text_schema(props["abstract"],choices)
    if "summary_note" in props:
        note=props["summary_note"].get("properties",{})
        if "body" in note:note["body"]=embedded_text_schema(note["body"],choices)
    schema["$defs"]={**schema.get("$defs",{}),**choices.defs}
    return schema


def extract_embedded_routes(report):
    """Normalize to the existing canonical public report shape.
    An invalid hint never deletes good prose or changes source_keys."""
    rows=[];stats={"legacy_or_missing":0,"invalid_shape":0,"invalid_count":0,"unexpected_incoming":0}
    def unwrap(value,gid,field="text",refs="passage_ids"):
        expected=list if field=="cells" else str
        if isinstance(value,expected):
            stats["legacy_or_missing"]+=1
            return value
        if not isinstance(value,dict) or not isinstance(value.get(field),expected):
            raise ValueError("invalid embedded report text/cells")
        ids=value.get(refs)
        if set(value)!={field,refs} or not isinstance(ids,list):
            stats["invalid_shape"]+=1
        elif len(ids)>MAX_EMBEDDED_REFS:
            stats["invalid_count"]+=1
        elif gid is None:
            if ids:stats["unexpected_incoming"]+=1
        else:
            rows.append({"group_id":gid,"passage_ids":ids})
        return value[field]
    for section in report.get("sections",[]):
        section["body"]=[unwrap(x,f"section.{section['id']}.{i}") for i,x in enumerate(section.get("body",[]))]
    for table in report.get("tables",[]):
        table["rows"]=[unwrap(x,f"table.{table['id']}.{i}",field="cells") for i,x in enumerate(table.get("rows",[]))]
    flow=report.get("flow_diagram") or {}
    if "steps" in flow:
        flow["steps"]=[unwrap(x,f"flow.edge.{i-1}" if i else None,refs="incoming_passage_ids")
                       for i,x in enumerate(flow["steps"])]
    if "caption" in flow:flow["caption"]=unwrap(flow["caption"],"flow.caption")
    if "abstract" in report and isinstance(report["abstract"],(dict,str)):
        report["abstract"]=unwrap(report["abstract"],"abstract.0")
    if "body" in (report.get("summary_note") or {}):
        note=report["summary_note"];note["body"]=unwrap(note["body"],"summary_note")
    print("Embedded draft route extraction: "+json.dumps({"rows":len(rows),**stats}))
    return rows


def resolve_refs(choices,ids,allowed,group,*,maximum=MAX_EMBEDDED_REFS):
    """Strictly resolve hints against this call's shown originals and scope."""
    if not isinstance(ids,list):raise ReviewResponseError("route_ref_shape",group)
    if len(ids)>maximum:raise ReviewResponseError("route_ref_count",group)
    result=[]
    for alias in ids:
        p=choices.resolve(alias,group)
        if p.source_key not in allowed:raise ReviewResponseError("route_ref_scope",group,p.source_key)
        if p.id not in result:result.append(p.id)
    return result


def refresh_group_routes(report,evidence,group_refs):
    """Only applied text changes own these replacement hints. Empty/invalid
    hints clear stale routes and force the ordinary full-scope fallback."""
    if not evidence:return
    routes=evidence[0].setdefault("draft_claim_routes",{})
    groups=groups_for(report)
    for gid,ids in group_refs.items():
        routes.pop(gid,None)
        if gid in groups and ids:
            routes[gid]={"signature":group_signature(groups[gid]),"passage_ids":ids}
    print("Draft route refresh: "+json.dumps({"updated":sum(bool(ids) and gid in groups for gid,ids in group_refs.items()),
        "cleared":sum(not ids or gid not in groups for gid,ids in group_refs.items())}))
