"""Reproduce the 12/31 gate shape with synthetic model responses, not live API."""
import copy
import json
import unittest
from unittest.mock import Mock,patch

import test_passage_index as f
import generate_report as gen
from test_source_usage_plan import api_response,slots
from report_pipeline.passage_index import PassageIndex,plan_sources,validate_plan
from report_pipeline.source_usage import reconcile_plan_usage_hints,plan_gate_error
from report_pipeline.source_evidence import EvidenceError


def narrow(index):
    fields=f.plan_for(index)["fields"]
    for item in fields.values():
        for anchor in item["anchors"]:
            if anchor["source_key"] not in {"source_1","source_2","source_3"}:
                anchor.update(source_key="source_2",passage_id=index.by_source["source_2"][0].id)
    return fields


def hints(index):
    return {key:{"field":"05","purpose":"Use original observation and limitation.",
                 "passage_ids":[index.by_source[key][0].id]} for key in index.documents}


class PlanUsageLinkageTests(unittest.TestCase):
    def setUp(self):
        self.index=PassageIndex(copy.deepcopy(f.DOCS))
        self.fields=narrow(self.index)
        self.hints=hints(self.index)
        _,self.shown=self.index.packet()

    def test_original_three_sources_plus_six_usage_hints_one_call(self):
        docs=copy.deepcopy(f.DOCS);client=Mock()
        before=copy.deepcopy(self.fields)
        def response(**kw):
            payload=json.loads(kw["input"][1]["content"])
            self.assertEqual(12,len(payload["requested_fields"]))
            aliases={key:doc["passages"][0][0] for key,doc in payload["documents"].items()}
            return api_response({"fields":{field:{"focus":row["focus"],"passage_ids":[aliases[a["source_key"]] for a in row["anchors"]]}
                                          for field,row in before.items()},
                                 "source_usage":{key:{"decision":"use","field":"05","purpose":self.hints[key]["purpose"],**slots(alias)}
                                                 for key,alias in aliases.items()}})
        client.responses.create.side_effect=response
        plan=gen.create_report_evidence_plan(client,"Movement",docs)
        self.assertEqual(12,len(plan["fields"]))
        self.assertEqual(4,len(plan_sources(plan["fields"])))
        self.assertEqual(["source_4"],plan["reconciled_usage_keys"])
        self.assertEqual(6,len(plan["source_usage_hints"]))
        selected,result=gen.ensure_source_usage_plan(client,"Movement",docs,plan)
        self.assertEqual(1,client.responses.create.call_count)
        self.assertEqual(docs,selected)
        self.assertEqual(6,len(result["source_usage"]))
        self.assertEqual(self.hints["source_4"],result["source_usage"]["source_4"])
        self.assertEqual(before["04"],result["fields"]["04"])
        self.assertEqual(before["quotation"],result["fields"]["quotation"])
        for field,item in before.items():
            self.assertEqual(item["focus"],result["fields"][field]["focus"])
            self.assertEqual(item["anchors"],result["fields"][field]["anchors"][:len(item["anchors"])])
        validate_plan({"fields":result["fields"]},self.index,self.shown)

    def test_reject_invalid_links_without_replacing_old_anchors(self):
        key="source_4";row=self.hints[key]
        cases=[
            ({**row,"field":"04"},"usage_field_not_planned",self.shown),
            ({**row,"field":"quotation"},"usage_field_not_planned",self.shown),
            ({**row,"purpose":""},"usage_hint_invalid",self.shown),
            ({**row,"passage_ids":["fake"]},"unknown_passage_id",self.shown),
            ({**row,"passage_ids":[self.index.by_source["source_5"][0].id]},"passage_source_mismatch",self.shown),
            (row,"passage_not_in_review_input",self.shown-set(row["passage_ids"])),
        ]
        for hint,code,shown in cases:
            with self.subTest(code=code):
                actual,meta=reconcile_plan_usage_hints(self.fields,{key:hint},self.index,shown)
                self.assertEqual(self.fields,actual)
                self.assertEqual(code,meta["deferred"][key])
                self.assertEqual((3,3),(meta["before"],meta["after"]))

    def test_no_creation_of_optional_or_required_fields_and_no_relaxed_quota(self):
        for omitted in ("04","quotation","05"):
            fields=copy.deepcopy(self.fields);fields.pop(omitted)
            linked,meta=reconcile_plan_usage_hints(fields,self.hints,self.index,self.shown)
            self.assertEqual(fields,linked)
            self.assertEqual(3,meta["after"])
        fields=copy.deepcopy(self.fields)
        for field in ("01","02","03"):fields.pop(field)
        linked,meta=reconcile_plan_usage_hints(fields,self.hints,self.index,self.shown)
        self.assertEqual(fields,linked)
        self.assertEqual(len(plan_sources(fields)),meta["after"])

    def test_anchor_cap_no_truncation_and_next_valid_source(self):
        docs=copy.deepcopy(f.DOCS)
        docs[1]["document_text"]+=" ".join([f"Distinct observation {i} with contextual details and measured limitations." for i in range(120)])
        index=PassageIndex(docs);fields=narrow(index);rows=hints(index);_,shown=index.packet()
        fields["05"]["anchors"]=[{"source_key":"source_2","passage_id":p.id} for p in index.by_source["source_2"][:8]]
        rows["source_5"]["field"]="06"
        linked,meta=reconcile_plan_usage_hints(fields,rows,index,shown)
        self.assertEqual(fields["05"],linked["05"])
        self.assertEqual("plan_missing_focus_or_anchors",meta["deferred"]["source_4"])
        self.assertEqual({"source_5":"06"},meta["linked"])
        self.assertEqual(4,meta["after"])
        validate_plan({"fields":linked},index,shown)

    def test_duplicate_hint_id_and_no_mutation(self):
        rows=copy.deepcopy(self.hints);rows["source_4"]["passage_ids"]*=2
        before=copy.deepcopy(self.fields)
        linked,meta=reconcile_plan_usage_hints(self.fields,rows,self.index,self.shown)
        self.assertEqual(before,self.fields)
        self.assertEqual(2,len(linked["05"]["anchors"]))
        self.assertEqual(4,meta["after"])
        again,meta2=reconcile_plan_usage_hints(linked,rows,self.index,self.shown)
        self.assertEqual(linked,again)
        self.assertEqual({},meta2["linked"])

    def test_unusable_distinct_from_linkage_and_partial_replan_still_fails(self):
        missing=set(self.index.documents)-plan_sources(self.fields)
        self.assertEqual("plan_source_usage_not_suitable",
                         plan_gate_error(self.fields,self.index,{k:"source_usage_not_suitable" for k in missing}).code)
        self.assertEqual("plan_source_linkage_insufficient",plan_gate_error(self.fields,self.index,{}).code)
        client=Mock()
        def response(**kw):
            payload=json.loads(kw["input"][1]["content"])
            aliases={key:doc["passages"][0][0] for key,doc in payload["documents"].items()}
            result={"fields":{field:{"focus":self.fields[field]["focus"],"passage_ids":[aliases[a["source_key"]] for a in self.fields[field]["anchors"]]}
                              for field in payload["requested_fields"]}}
            if "source_usage" in kw["text"]["format"]["schema"]["required"]:
                result["source_usage"]={key:{"decision":"not_suitable","reason":"No relevant support"} for key in aliases}
            return api_response(result)
        client.responses.create.side_effect=response
        with self.assertRaises(EvidenceError) as exc:
            gen.create_report_evidence_plan(client,"Movement",f.DOCS)
        self.assertEqual(2,client.responses.create.call_count)
        self.assertEqual("plan_source_usage_not_suitable",exc.exception.code)
        self.assertEqual("evidence_plan",exc.exception.operation_phase)


if __name__=="__main__":
    unittest.main()
