"""Reproduce missing source-usage links with supplied revalidated originals.
No API client, original retrieval, report creation or publication.
All response choices are synthetic; this proves format and routing, not truth.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import generate_report as gen
from report_pipeline.case_evidence import qualified_case
from report_pipeline.passage_index import PassageIndex, PLAN_FIELDS
from report_pipeline.source_documents import finalize_verified_documents
from report_pipeline.source_usage import REF_SLOTS, derive_usage, validate_usage


def run_replay(docs):
    chosen=finalize_verified_documents(docs)
    index=PassageIndex(chosen)
    keys=list(index.documents)
    case_keys=[key for key,doc in index.documents.items() if doc in qualified_case(chosen)]
    missing="source_5" if "source_5" not in case_keys else next(key for key in keys if key not in case_keys)
    used=[key for key in keys if key!=missing]
    fields={}
    for i,field in enumerate(PLAN_FIELDS):
        keys_for=case_keys if field=="04" else [used[i%len(used)]]
        fields[field]=keys_for
    # Verify that all five originals actually appear in the synthetic outline.
    assert {key for values in fields.values() for key in values}==set(used)
    def build_assignment(alias):
        return {"decision":"use","field":"05","purpose":"Synthetic planning-only slot test",**dict(zip(REF_SLOTS,[alias,None,None,None]))}
    def response(value):
        return SimpleNamespace(id="synthetic",status="completed",output=[],output_text=json.dumps(value),usage=None)
    def mock_reply(**kwargs):
        payload=json.loads(kwargs["input"][1]["content"])
        aliases={key:doc["passages"][0][0] for key,doc in payload["documents"].items()}
        if "requested_fields" in payload:
            return response({"fields":{field:{"focus":"Synthetic outline only","passage_ids":[aliases[key] for key in fields[field]]} for field in PLAN_FIELDS},
                             "source_usage":{key:build_assignment(alias) for key,alias in aliases.items()}})
        return response({"assignments":{key:build_assignment(alias) for key,alias in aliases.items()}})
    client=Mock()
    client.responses.create.side_effect=mock_reply
    plan=gen.create_report_evidence_plan(client,"Wetland ecosystems",chosen)
    assert len(derive_usage(plan,index))==5
    selected,complete=gen.ensure_source_usage_plan(client,"Wetland ecosystems",chosen,plan,pool=docs)
    assert client.responses.create.call_count==1 and len(complete["source_usage"])==6 and selected==chosen
    validate_usage(complete["source_usage"],index)
    # Simulate legacy five-ref overflow, then new slots with only existing IDs.
    targeted=Mock()
    def retry(**kwargs):
        payload=json.loads(kwargs["input"][1]["content"])
        assert payload["missing_sources"]==[missing]
        alias=payload["documents"][missing]["passages"][0][0]
        if targeted.responses.create.call_count==1:
            return response({"assignments":{missing:{"decision":"use","field":"05","purpose":"synthetic invalid legacy","passage_ids":[alias]*5}}})
        return response({"assignments":{missing:build_assignment(alias)}})
    targeted.responses.create.side_effect=retry
    plan.pop("source_usage_hints",None)
    selected,fixed=gen.ensure_source_usage_plan(targeted,"Wetland ecosystems",chosen,plan,pool=docs)
    assert targeted.responses.create.call_count==2 and selected==chosen
    assert len(validate_usage(fixed["source_usage"],index))==6
    print("SOURCE USAGE SLOT REPLAY: "+json.dumps({"qualified":len(docs),"selected":6,"case_sources":len(case_keys),"missing":missing,"initial_outline":5,
        "inline_usage":6,"inline_mock_requests":1,"retry_usage":6,"targeted_mock_requests":2,"paid_api_calls":0,"publication":"none","scope":"format and original IDs, not semantic AI assessment"}))
    return True

if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("revalidated_originals_json")
    args=parser.parse_args()
    run_replay(json.loads(Path(args.revalidated_originals_json).read_text(encoding="utf-8")))
