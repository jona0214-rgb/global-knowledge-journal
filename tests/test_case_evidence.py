import copy
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import generate_report as gen
from report_pipeline.case_evidence import empty_case, has_case, qualified_case
from report_pipeline.source_documents import finalize_verified_documents, EvidenceError
from report_pipeline.passage_index import PassageIndex, PLAN_FIELDS, validate_plan, ReviewResponseError
from test_source_registry import doc, candidates_response, NOW
from report_pipeline.source_registry import make_entry, reuse_entry
from report_pipeline.source_evidence import discover_candidates, prioritize_case_candidates, discovery_case_hints


def account(i, *, name="Kissimmee restoration project", origin=None, domain=None, role="secondary"):
    d = doc(i, direct=role=="firsthand")
    d["url"] = d["document_url"] = f"https://{domain or f'publisher{i}.org'}/case"
    d["publisher"] = f"Publisher {i}"
    d["document_metadata"]["citation_journal_title"]=[d["publisher"]]
    d["case_evidence"] = {"role": role, "name": name, "origin": origin or f"Evidence producer {i}"}
    return d


class CaseEvidenceTests(unittest.TestCase):
    def test_primary_type_not_automatically_case(self):
        docs = [doc(i) for i in range(6)]
        docs[0]["kind"] = "primary_research"
        self.assertFalse(has_case(docs))
        with self.assertRaises(EvidenceError):
            finalize_verified_documents(docs)

    def test_two_secondary_same_case_distinct_origin_required(self):
        a, b = account(10), account(11)
        context = [doc(i) for i in range(1,7)]
        chosen = finalize_verified_documents(context + [a,b])
        self.assertEqual(6,len(chosen))
        self.assertEqual([a,b],qualified_case(chosen))
        for changed in (account(11, name="Other project"), account(11, origin=a["case_evidence"]["origin"]),
                        account(11, domain="publisher10.org")):
            with self.subTest(changed=changed["case_evidence"]):
                self.assertFalse(has_case([a, changed]))
        self.assertFalse(has_case([a]))

    def test_firsthand_preferred_and_case_locked(self):
        a,b = account(10),account(11)
        c = account(12, name="Other real case", role="firsthand")
        selected = finalize_verified_documents([a,b,c]+[doc(i) for i in range(1,7)])
        self.assertEqual([c],qualified_case(selected))
        self.assertEqual("context",selected[0]["case_evidence"]["role"])

    def test_plan_requires_both_secondary_accounts(self):
        docs = finalize_verified_documents([account(10), account(11)] + [doc(i) for i in range(1,7)])
        index = PassageIndex(docs)
        _, shown = index.packet()
        plan = {"fields": {f: {"focus":"Actual identified event", "anchors":[
            {"source_key": k, "passage_id":index.by_source[k][0].id}
            for k in (["source_1","source_2"] if f=="04" else [f"source_{i%6+1}"])]}
            for i,f in enumerate(PLAN_FIELDS)}}
        validate_plan(plan,index,shown)
        plan["fields"]["04"]["anchors"].pop()
        with self.assertRaises(ReviewResponseError):
            validate_plan(plan,index,shown)

    def test_named_case_target_is_sent_to_followup_search(self):
        # First search obtains one secondary and enough contextual sources; another
        # targeted search must not mistake unrelated context for corroboration.
        first = account(10)
        second = account(11)
        docs = [doc(i) for i in range(1,7)] + [first,second]
        urls = [d["url"] for d in docs]
        def response(items):
            return {"id":"mock","status":"completed","output":[{"type":"web_search_call","status":"completed",
                "action":{"type":"search","sources":[{"url":u,"type":"url"} for u in items]}}]}
        client=Mock()
        client.responses.create.side_effect=[response(urls[:7]),response(urls[7:])]
        with patch.object(gen,"retrieve_candidates",side_effect=lambda batch,**kw:[
                copy.deepcopy(d) for c in batch for d in docs if c["url"]==d["url"]]), \
             patch.object(gen,"assess_source_documents",side_effect=lambda c,t,d,**kw:d) as assess, \
             patch.object(gen,"discover_external_candidates",return_value=[]):
            result=gen.research_report_sources(client,"2026-12-29","wetlands")
        requests=[json.loads(c.kwargs["input"][1]["content"]) for c in client.responses.create.call_args_list]
        self.assertEqual("case_discovery",requests[0]["search_phase"])
        self.assertEqual("case_only",requests[1]["search_phase"])
        self.assertEqual([first["case_evidence"]["name"]],requests[1]["case_targets"])
        self.assertEqual([first["case_evidence"]["name"]],assess.call_args.kwargs["case_targets"])
        self.assertEqual(2,len(qualified_case(result)))

    def test_optional_cited_case_labels_prioritize_without_accepting_prose_urls(self):
        t = "CONTEXT: overview citation\nCASE: Named project | case citation\nCASE: Invented | https://invented.org"
        start = t.index("case citation")
        response = {"status":"completed","output":[{"type":"web_search_call","status":"completed"},
            {"type":"message","content":[{"type":"output_text","text":t,"annotations":[
                {"type":"url_citation","url":"https://context.org/a","title":"Background",
                 "start_index":0,"end_index":10},
                {"type":"url_citation","url":"https://case.org/a","title":"Case",
                 "start_index":start,"end_index":start+4}]}]}]}
        candidates,_=discover_candidates(response)
        ordered=prioritize_case_candidates(candidates)
        self.assertEqual(["https://case.org/a","https://context.org/a"],[d["url"] for d in ordered])
        self.assertEqual(["Named project"],discovery_case_hints(ordered))

    def test_cache_preserves_case_role_and_revalidates_anchor(self):
        a=account(10)
        entry=make_entry(a,NOW,100,1)
        self.assertIsNotNone(entry)
        fresh=reuse_entry(entry,a)
        self.assertEqual(a["case_evidence"],fresh["case_evidence"])
        self.assertFalse(has_case([fresh]))
        self.assertTrue(has_case([fresh,account(11)]))
        changed=copy.deepcopy(a);changed["document_text"]+=" Changed"
        self.assertIsNone(reuse_entry(entry,changed))


if __name__ == "__main__":
    unittest.main()
