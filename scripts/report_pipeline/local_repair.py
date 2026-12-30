"""Bounded draft patches with code-owned target locations. Never publish here."""
from __future__ import annotations

from copy import deepcopy

from .claim_evidence import collect_units
from .passage_index import UnsupportedEvidenceError


MAX_REPAIR_SLOTS_PER_ROUND = 12
MAX_REPAIR_SLOTS_PER_CALL = 6
ROUTING_REASONS = {"missing_evidence", "insufficient_context", "unsupported_claim", "wrong_source"}


def repair_slots(report, error):
    """Map exact reviewer unit IDs to one mutable paragraph/row/text object.
    Unlocalized or unsupported targets fail closed; fields and source IDs cannot
    be supplied as arbitrary paths by the model.
    """
    units = {u["id"]: u for u in collect_units(report)}
    issues = getattr(error, "issues", []) or [{"field": error.field, "code": error.code, "detail": str(error)[:300]}]
    slots = {}
    for issue in issues:
        field = issue.get("field")
        unit = units.get(field) or next((u for u in units.values() if u["group"] == field), None)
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
        elif root == "summary_note":
            path = ("summary_note", "body")
        elif root == "term" and len(parts) == 2:
            path = ("term_box", "items", int(parts[1]), "description")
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
        if not isinstance(value, str) and not (isinstance(value, list) and all(isinstance(x, str) for x in value)):
            raise error
        slot = slots.setdefault(group, {"path": path, "value": value,
            "source_keys": unit["source_keys"], "context": unit["context"], "issues": []})
        slot["issues"].append({"unit_id": unit["id"], "text": " ".join(u["text"] for u in units.values() if u["group"] == group) if field == group else unit["text"],
                               "code": str(issue.get("code", ""))[:80], "detail": str(issue.get("detail", ""))[:500]})
    for group, slot in slots.items():
        slot["allow_route"] = group.startswith(("section.05.", "section.06.")) and any(
            issue["code"] in ROUTING_REASONS for issue in slot["issues"])
    if not slots or len(slots) > MAX_REPAIR_SLOTS_PER_ROUND:
        raise error
    return slots


def can_route(slot):
    path = slot["path"]
    return slot.get("allow_route", False) and path[0] == "sections"


def repair_batches(slots):
    """Group compatible targets within a bounded round. Neither a 7th slot
    nor a source-scope change forces a full rewrite."""
    normal = {key: value for key, value in slots.items() if not can_route(value)}
    routed = {key: value for key, value in slots.items() if can_route(value)}
    for group in (normal, routed):
        keys = sorted(group, key=lambda key: (tuple(sorted(group[key]["source_keys"])), key))
        for start in range(0, len(keys), MAX_REPAIR_SLOTS_PER_CALL):
            yield {key: group[key] for key in keys[start:start + MAX_REPAIR_SLOTS_PER_CALL]}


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
            at(result, path[:-1])[path[-1]] = new
            changed = True
    if not changed:
        raise UnsupportedEvidenceError("부분 근거 수정에서 변경된 내용 없음")
    result.pop("_claim_audit", None)
    result.pop("claim_citations", None)
    return result
