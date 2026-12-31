"""Bounded draft patches with code-owned target locations. Never publish here."""
from __future__ import annotations

from copy import deepcopy
import re

from .claim_evidence import collect_units, editorial_label, SENTENCE, normalized_text
from .passage_index import UnsupportedEvidenceError


MAX_REPAIR_SLOTS_PER_CALL = 6
ROUTING_REASONS = {"missing_evidence", "insufficient_context", "unsupported_claim", "wrong_source", "claim_named_source_mismatch","source_usage_verified_missing"}


def repair_slots(report, error):
    """Map exact reviewer unit IDs to one mutable paragraph/row/text object.
    Unlocalized or unsupported targets fail closed; fields and source IDs cannot
    be supplied as arbitrary paths by the model.
    """
    units = {u["id"]: u for u in collect_units(report)}
    issues = getattr(error, "issues", []) or [{"field": error.field, "code": error.code, "detail": str(error)[:300]}]
    # A comparison conflict originates in the row *and its column labels*.
    # Derive actual affected header slots from the report, never from model
    # supplied paths. Re-audit every row through its changed context.
    expanded=list(issues)
    from .claim_context import BARE_TIME_HEADER
    for issue in issues:
        if issue.get("code")!="claim_comparator_header_conflict":continue
        m=re.match(r"table\.(table_[1-3])\.",str(issue.get("field","")))
        if not m:continue
        table=next((t for t in report.get("tables",[]) if t.get("id")==m[1]),None)
        if not table:continue
        for i,h in enumerate(table.get("headers",[])):
            if BARE_TIME_HEADER.search(h):
                expanded.append({**issue,"field":f"table.{m[1]}.header.{i}"})
        from .claim_context import SAME_TITLE
        if "전후" in table.get("title","") or SAME_TITLE.search(table.get("title","")):
            expanded.append({**issue,"field":f"table.{m[1]}.title"})
    slots = {}
    for issue in expanded:
        field = issue.get("field")
        unit = units.get(field) or next((u for u in units.values() if u["group"] == field), None)
        if not unit and isinstance(field,str) and (m:=re.fullmatch(r"table\.(table_[1-4])\.header\.(\d+)",field)):
            table=next((x for x in report.get("tables",[]) if x.get("id")==m.group(1)),None)
            pos=int(m.group(2))
            if table is not None and pos<len(table.get("headers",[])):
                unit={"id":field,"group":field,"text":table["headers"][pos],"source_keys":[f"source_{i}" for i in range(1,len(report["sources"])+1)],"context":table.get("title","")}
        if not unit and isinstance(field,str) and (m:=re.fullmatch(r"term\.(\d+)\.label",field)):
            pos=int(m.group(1));items=report.get("term_box",{}).get("items",[])
            if pos<len(items):
                unit={"id":field,"group":field,"text":items[pos]["term"],"source_keys":[f"source_{i}" for i in range(1,len(report["sources"])+1)],"context":"핵심 용어"}
        if not unit:
            raise error
        group = unit["group"]
        parts = group.split(".")
        root = parts[0]
        path = None
        if root == "section" and len(parts) == 3:
            idx = next(i for i, s in enumerate(report["sections"]) if s["id"] == parts[1])
            path = ("sections", idx, "body", int(parts[2]))
        elif root == "heading" and len(parts)==2:
            idx=next(i for i,s in enumerate(report["sections"]) if s["id"]==parts[1])
            path=("sections",idx,"title")
        elif root=="subtitle":
            path=("subtitle",)
        elif root == "abstract" and len(parts) == 2:
            path = ("abstract", int(parts[1])) if isinstance(report["abstract"], list) else ("abstract",)
        elif root == "flow":
            path=("flow_diagram",)
        elif root == "summary_note":
            path = ("summary_note", "body")
        elif root == "term" and len(parts) == 3 and parts[2]=="label":
            path = ("term_box", "items", int(parts[1]), "term")
        elif root == "term" and len(parts) == 2:
            path = ("term_box", "items", int(parts[1]), "description")
        elif root=="table" and len(parts)==4 and parts[2]=="header" and parts[3].isdigit():
            idx=next(i for i,t in enumerate(report["tables"]) if t["id"]==parts[1])
            path=("tables",idx,"headers",int(parts[3]))
        elif root == "table" and len(parts) == 3:
            idx = next(i for i, t in enumerate(report["tables"]) if t["id"] == parts[1])
            path = ("tables", idx, "rows", int(parts[2])) if parts[2].isdigit() else ("tables", idx, parts[2])
        elif root == "note" and len(parts) == 2:
            path = ("section_notes", int(parts[1]), "body")
        elif root == "takeaway" and len(parts) == 2:
            idx = int(parts[1])
            path = ("takeaways", idx, "body") if isinstance(report["takeaways"][idx], dict) else ("takeaways", idx)
        elif root == "reading" and len(parts) == 2:
            path = ("further_reading", int(parts[1]), "reason")
        elif root == "source" and len(parts) == 2:
            path = ("sources", int(parts[1])-1, "used_for")
        # No automatic rewriting of topic identity, source bibliographies, or
        # case assignments. A quotation has its own source-bound repair.
        if path is None:
            raise error
        value = at(report, path)
        if path==("flow_diagram",):
            value=list(value.get("steps",[]))+[value.get("caption","")]
        if not isinstance(value, str) and not (isinstance(value, list) and all(isinstance(x, str) for x in value)):
            raise error
        slot = slots.setdefault(group, {"path": path, "value": value,
            "source_keys": unit["source_keys"], "context": unit["context"], "issues": []})
        slot["issues"].append({"unit_id": unit["id"], "text": (" ".join(u["text"] for u in units.values() if u["group"] == group) or unit["text"]) if field == group else unit["text"],
                               "code": str(issue.get("code", ""))[:80], "detail": str(issue.get("detail", ""))[:500]})
    for group, slot in slots.items():
        reasons={issue["code"] for issue in slot["issues"]}
        # A specific wrong-source finding may repair an ordinary explanation
        # using another already selected original. The direct case and
        # paraphrase are still locked. Context shortages alone are not a
        # license to search every source for unrelated claims.
        slot["allow_route"] = (
            group.startswith(("section.05.", "section.06.")) and bool(reasons & ROUTING_REASONS)
        ) or (
            group.startswith("section.") and not group.startswith("section.04.") and bool(reasons & {"wrong_source","claim_named_source_mismatch","source_usage_verified_missing"})
        )
    if not slots:
        raise error
    return slots


def can_route(slot):
    path = slot["path"]
    return slot.get("allow_route", False) and path[0] == "sections"


def repair_priority(group, slot):
    codes={i["code"] for i in slot["issues"]}
    if group.startswith("section.04.") or codes & {"claim_numeric_mismatch","wrong_number","overstated_causality","translation_mismatch","metric_meaning_mismatch","status_mismatch","claim_event_phase_conflict","claim_event_method_conflict","claim_comparator_header_conflict","claim_activity_status_conflict"}:
        return 0
    if not group.startswith(("heading.","source.")) and not group.endswith(".title"):
        return 1 if codes & {"unsupported_claim","missing_evidence","insufficient_context"} else 2
    return 3


def repair_batches(slots):
    """Prioritize risky factual repairs, then evidence, then editing. A
    per-call slot cap limits context size; the per-run budget controls total."""
    keys=sorted(slots,key=lambda key:(repair_priority(key,slots[key]),can_route(slots[key]),tuple(sorted(slots[key]["source_keys"])), key))
    batch={}
    for key in keys:
        if batch and (len(batch)>=MAX_REPAIR_SLOTS_PER_CALL or can_route(slots[key])!=can_route(next(iter(batch.values())))):
            yield batch
            batch={}
        batch[key]=slots[key]
    if batch:yield batch


def neutralize_labels(report,slots):
    """A failed title can be replaced with a neutral code-owned label;
    no empirical claim survives under the new label. Rows/body are untouched."""
    result=deepcopy(report)
    remaining={}
    changed=[]
    for group,slot in slots.items():
        label=editorial_label(result,group)
        if label and label!=slot["value"]:
            at(result,slot["path"][:-1])[slot["path"][-1]]=label
            changed.append(group)
        else:
            remaining[group]=slot
    if changed:
        result.pop("_claim_audit",None);result.pop("claim_citations",None)
        print("Editorial labels normalized: "+str(changed))
    return result,remaining


def prune_optional_sentences(report,slots):
    """Final-round fallback: remove only exact failing optional sentences
    when useful text survives. The full structure and independent audit
    still run afterward; do not truncate the required case or tables."""
    result=deepcopy(report)
    remaining={}
    for group,slot in slots.items():
        if not group.startswith(("section.05.","section.06.")) or not isinstance(slot["value"],str):
            remaining[group]=slot;continue
        parts=SENTENCE.split(normalized_text(slot["value"]))
        remove=set()
        for issue in slot["issues"]:
            uid=issue["unit_id"]
            if uid.startswith(group+".") and uid.rsplit(".",1)[1].isdigit():
                n=int(uid.rsplit(".",1)[1])
                if n<len(parts) and parts[n]==issue["text"]:
                    remove.add(n)
        text=" ".join(p for i,p in enumerate(parts) if i not in remove)
        if len(remove)!=len({i["unit_id"] for i in slot["issues"]}) or len(text)<150 or not remove:
            remaining[group]=slot;continue
        at(result,slot["path"][:-1])[slot["path"][-1]]=text
        print("Optional unsupported statements removed: "+group)
        result.pop("_claim_audit",None);result.pop("claim_citations",None)
    return result,remaining


def at(report, path):
    for key in path:
        report = report[key]
    return report


def apply_slots(report, slots, replacements):
    if not isinstance(replacements, dict) or set(replacements) != set(slots):
        raise UnsupportedEvidenceError("부분 근거 수정의 대상 키 불일치")
    result = deepcopy(report)
    changed = False
    for group, slot in slots.items():
        old, new = slot["value"], replacements[group]
        if isinstance(old, str):
            valid = isinstance(new, str) and bool(new.strip())
        else:
            valid = isinstance(new, list) and len(new) == len(old) and all(isinstance(x, str) and x.strip() for x in new)
        if not valid:
            raise UnsupportedEvidenceError("부분 근거 수정 형식 불일치", field=group)
        if new != old:
            path = slot["path"]
            if path==("flow_diagram",):
                result["flow_diagram"]["steps"]=new[:-1]
                result["flow_diagram"]["caption"]=new[-1]
            else:
                at(result, path[:-1])[path[-1]] = new
            changed = True
    if not changed:
        raise UnsupportedEvidenceError("부분 근거 수정에서 변경된 내용 없음",code="claim_repair_no_change")
    result.pop("_claim_audit", None)
    result.pop("claim_citations", None)
    return result


def repair_wire_property(slot,choices,*,routed=False):
    """Same schema used by production and the limited structure test."""
    from .draft_routes import embedded_text_schema
    from .passage_index import strict_object
    value={"type":"array","items":{"type":"string"},"minItems":len(slot["value"]),"maxItems":len(slot["value"])} if isinstance(slot["value"],list) else {"type":"string"}
    allowed=set(slot["source_keys"])
    prop=embedded_text_schema(value,choices,allowed)
    extras=set(choices.packet)-allowed
    if routed and extras:
        nullable={"anyOf":[choices.options(extras),{"type":"null"}]}
        prop["properties"].update({"additional_ref_1":deepcopy(nullable),"additional_ref_2":deepcopy(nullable)})
        prop["required"].extend(["additional_ref_1","additional_ref_2"])
    return prop


def decode_repair_row(group,slot,row,prop,choices):
    """Validate exactly one response row; no invalid alias is ever attached.
    Valid prose and proof hints are returned separately from semantic approval."""
    from .draft_routes import resolve_refs
    from .passage_index import ReviewResponseError
    if not isinstance(row,dict) or set(row)!=set(prop["properties"]):
        raise ReviewResponseError("repair_row_shape",group)
    text=row["text"];old=slot["value"]
    valid=(isinstance(text,str) and bool(text.strip())) if isinstance(old,str) else (
        isinstance(text,list) and len(text)==len(old) and all(isinstance(x,str) and x.strip() for x in text))
    if not valid:raise ReviewResponseError("repair_text_shape",group)
    from .editorial_quality import slot_text_issues
    if problems:=slot_text_issues(group,text,slot.get("context","")):
        raise ReviewResponseError(problems[0],group)
    refs=resolve_refs(choices,row["passage_ids"],set(slot["source_keys"]),group)
    extra=set()
    if "additional_ref_1" in row:
        for key in ("additional_ref_1","additional_ref_2"):
            alias=row[key]
            if alias is None:continue
            p=choices.resolve(alias,group)
            if p.source_key in slot["source_keys"] or not can_route(slot):
                raise ReviewResponseError("repair_additional_scope",group,p.source_key)
            if text==old:
                raise ReviewResponseError("repair_additional_without_text_change",group,p.source_key)
            extra.add(p.source_key)
            if p.id not in refs:refs.append(p.id)
    return text,refs,extra
