"""Draft-only review contract. Source qualification and cache policy are untouched."""
from .passage_index import (PassageChoices, ReviewResponseError, UnsupportedEvidenceError,
                            strict_object, resolve_whole_verdict as legacy_resolve)


def whole_expected(report, index):
    from .source_observation import case_omitted
    expected = {s["id"]: set(s.get("source_keys", [])) for s in report["sections"] if not case_omitted(report,s)}
    expected["quotation"] = {key for key, doc in index.documents.items()
                             if doc["url"] == report.get("quotation", {}).get("source_url")}
    return expected


def whole_choice_schema(choices: PassageChoices, report: dict):
    # Each mandatory field/source pair has its OWN enum; the reviewer cannot
    # attach a Korean background source to an unrelated US case.
    from .claim_evidence import collect_units
    expected = whole_expected(report, choices.index)
    targets = list(dict.fromkeys(u["group"] for u in collect_units(report)))
    issue = strict_object({"field": {"type": "string", "enum": targets or ["unresolved"]},
        "code": {"type": "string", "enum": ["unsupported_claim", "wrong_number", "wrong_source",
            "overstated_causality", "translation_mismatch", "missing_evidence", "other"]},
        "detail": {"type": "string"}})
    anchors = strict_object({field: strict_object({
        key: {"type": "array", "items": choices.options({key})}
        for key in sorted(keys) if key in choices.packet
    }) for field, keys in expected.items()})
    return {**strict_object({"passed": {"type": "boolean"}, "issues": {"type": "array", "items": issue},
                            "anchors": anchors}), "$defs": choices.defs}


def decode_whole_choices(value, choices: PassageChoices, report: dict):
    if not isinstance(value, dict) or type(value.get("passed")) is not bool or not isinstance(value.get("issues"), list):
        raise ReviewResponseError("whole_result_shape")
    # A substantive rejection is never converted to approval or accepted as a
    # source correction. Repair only the exact reported text group later.
    if not value["passed"] or value["issues"]:
        return value
    expected = whole_expected(report, choices.index)
    rows = value.get("anchors")
    if not isinstance(rows, dict) or set(rows) != set(expected):
        raise ReviewResponseError("whole_anchors_missing")
    anchors = []
    for field, keys in expected.items():
        if not isinstance(rows[field], dict) or set(rows[field]) != keys:
            raise ReviewResponseError("whole_pair_missing", field)
        for key in sorted(keys):
            aliases = rows[field][key]
            if not isinstance(aliases, list) or not aliases:
                raise ReviewResponseError("whole_pair_missing", field, key)
            seen = set()
            for alias in aliases:
                p = choices.resolve(alias, field)
                if p.source_key != key:
                    raise ReviewResponseError("whole_field_source_mismatch", field, p.source_key)
                if p.id not in seen:
                    anchors.append({"field": field, "source_key": key, "passage_id": p.id})
                    seen.add(p.id)
    return {**value, "anchors": anchors}


def resolve_whole_verdict(report, index, value, shown):
    try:
        return legacy_resolve(report,index,value,shown)
    except UnsupportedEvidenceError as exc:
        exc.issues = [item for item in value.get("issues", []) if isinstance(item, dict)]
        raise


def planned_writer_packet(index, plan, topic):
    """Use exact original windows from the validated plan plus topic context.
    Full original documents remain in memory for independent final review.
    """
    compact, _ = index.packet(topic=topic, compact=True)
    anchors = {key: set() for key in compact}
    for field, item in plan.get("fields", {}).items():
        for link in item["anchors"]:
            passage = index.resolve(link["source_key"], link["passage_id"], field=field)
            docs = index.by_source[passage.source_key]
            i = docs.index(passage)
            anchors[passage.source_key].update(p.id for p in docs[max(0,i-1):i+2])
    for key,row in plan.get("source_usage",{}).items():
        for pid in row["passage_ids"]:
            passage=index.resolve(key,pid,field=row["field"])
            docs=index.by_source[key];i=docs.index(passage)
            anchors[key].update(p.id for p in docs[max(0,i-1):i+2])
    for key,card in plan.get("source_fact_cards",{}).items():
        for pid in [*card.get("facets",{}).values(),card.get("name_passage_id")] :
            if not pid:continue
            passage=index.resolve(key,pid)
            docs=index.by_source[key];i=docs.index(passage)
            anchors[key].update(p.id for p in docs[max(0,i-1):i+2])
    for card in plan.get("source_measurements",{}).values():
        passage=index.resolve(card["source_key"],card["passage_id"])
        anchors[passage.source_key].add(passage.id)
    from .status_cards import writer_status_passage_ids
    for key,ids in writer_status_passage_ids(index).items():anchors[key].update(ids)
    from .reader_context import writer_case_context_ids
    for key,ids in writer_case_context_ids(index,plan).items():
        anchors[key].update(ids)
    result = {}
    for key, doc in compact.items():
        chosen = anchors[key] | {pid for pid,_ in doc["passages"]}
        passages = [[p.id,p.text] for p in index.by_source[key] if p.id in chosen]
        result[key] = {**doc, "passages":passages,
                       "partial_view":len(passages) != len(index.by_source[key])}
    return result
