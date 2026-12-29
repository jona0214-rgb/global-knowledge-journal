from datetime import timedelta
import copy
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import generate_report as gen
from report_pipeline.cache_url import attempt_key, normalize_cache_url, public_url
from report_pipeline.source_registry import (SourceRecovery, cache_entry_result, make_entry, reuse_entry, REGISTRY, STATE)
from test_source_registry import doc, NOW, TOPIC, REPORT_DATE, POLICY, transfer


class CacheURLTests(unittest.TestCase):
    def test_tracking_only_removed_and_normalization_idempotent(self):
        clean = "https://example.org/article"
        for query in ("utm_source=chatgpt.com", "UTM_MEDIUM=referral&gclid=abc",
                      "fbclid=xyz&%75tm_campaign=demo", "utm_source="):
            value = clean + "?" + query
            self.assertEqual((clean, "tracking_removed"), normalize_cache_url(value))
            self.assertEqual(clean, public_url(public_url(value)))
            self.assertEqual(attempt_key(clean), attempt_key(value))

    def test_only_route_specific_public_selectors_preserved(self):
        fixtures = [
            "https://www.hup.harvard.edu/catalog.php?isbn=9781234567890",
            "https://kif.re.kr/research/view.do?seq=1234",
            "https://bok.or.kr/contents/contents.do?menuNo=123456",
            "https://nepis.epa.gov/Exe/ZyPDF.cgi?Dockey=P100ABCD.PDF",
        ]
        for clean in fixtures:
            raw = clean + "&utm_source=chatgpt.com"
            self.assertEqual((clean, "selector_and_tracking"), normalize_cache_url(raw))
            self.assertEqual((clean, "public_selector"), normalize_cache_url(clean))
            self.assertEqual(clean, public_url(public_url(raw)))
        self.assertEqual("", public_url("https://other.org/research/view.do?seq=1234"))
        self.assertEqual("", public_url("https://kif.re.kr/other?seq=1234"))
        self.assertEqual("", public_url("https://kif.re.kr/research/view.do?seq=1234&seq=5678"))
        self.assertEqual("", public_url("https://kif.re.kr/research/view.do?seq=secret"))
        self.assertNotEqual(attempt_key("https://kif.re.kr/research/view.do?seq=1"),
                            attempt_key("https://kif.re.kr/research/view.do?seq=2"))

    def test_signed_sensitive_and_unknown_queries_never_persist(self):
        for query in ("token=SECRET_CANARY", "utm_source=x&key=12345678901234567",
                      "X-Amz-Signature=SECRET_CANARY", "session_id=SECRET_CANARY",
                      "%74oken=SECRET_CANARY", "page=2", "utm_source=x;token=SECRET_CANARY",
                      "utm_source=%QQ", "utm_source=x&foo", "utm_source=x&", "utm_source=x&&utm_medium=y"):
            raw = "https://example.org/article?" + query
            clean, reason = normalize_cache_url(raw)
            self.assertFalse(clean, (raw, reason))
            self.assertRegex(attempt_key(raw),r"^sha256:[0-9a-f]{64}$")
        self.assertFalse(public_url("https://example.org/signed/abc"))
        self.assertFalse(public_url("https://example.org/%00path"))
        for raw in ("https://guest:pass@example.org/a", "https://127.0.0.1/a", "https://example.org:8443/a",
                    "https://host.internal/a", "http://example.org/a"):
            self.assertFalse(public_url(raw))

    def test_normalized_cache_reuse_requires_fresh_exact_identity_content_and_anchor(self):
        original = doc(1, True)
        original["url"] += "?utm_source=chatgpt.com"
        original["document_url"] += "?fbclid=123"
        entry, reason = cache_entry_result(original,NOW,100,1)
        self.assertEqual("stored_normalized",reason)
        self.assertEqual("https://example.org/1",entry["url"])
        self.assertEqual("https://example.org/1",entry["document_url"])
        fresh = doc(1,True)
        self.assertIsNotNone(reuse_entry(entry,fresh))
        changed = doc(1,True,changed=True)
        self.assertIsNone(reuse_entry(entry,changed))
        changed = doc(1,True)
        changed["document_metadata"]["citation_title"] = ["Different paper"]
        self.assertIsNone(reuse_entry(entry,changed))
        changed = doc(1,True)
        changed["doi_check"]["status"] = "retracted"
        self.assertIsNone(reuse_entry(entry,changed))
        changed = doc(1,True)
        changed["document_url"] += "?session=SECRET_CANARY"
        self.assertIsNone(reuse_entry(entry,changed))

    def test_registry_attempt_hash_no_secret_and_controlled_rejection_reasons(self):
        with tempfile.TemporaryDirectory() as root:
            first,second = Path(root)/"first",Path(root)/"second"
            rec=SourceRecovery(first,REPORT_DATE,TOPIC,POLICY,100,1,now=lambda:NOW)
            one=doc(1,True);one["url"]+="?utm_source=chatgpt.com";one["document_url"]+="?utm_campaign=ref"
            two=doc(2);two["url"]+="?token=SECRET_CANARY"
            three=doc(3);three["document_url"]+="?unknown=SECRET_CANARY"
            four=doc(4);four["qualification_anchor_start"]=2
            rec.record_attempt(two["url"],"attempted",route="hosted_search")
            rec.record_qualified([one,two,three,four])
            rec.record_qualified([one,two,three,four])  # idempotent outcomes
            rec.finish(error=RuntimeError("blocked"))
            state=json.loads((first/"upload"/STATE).read_bytes())
            self.assertEqual({"stored_normalized":1,"source_sensitive_query":1,"final_unapproved_query":1,"invalid_anchor":1},
                             state["cache"]["cache_registration"])
            self.assertEqual(1,state["cache"]["attempted_hash_only"])
            self.assertEqual(4,len(state["attempted"]))
            self.assertEqual(1,len(rec.entries))
            for f in (REGISTRY,STATE):
                raw=(first/"upload"/f).read_text()
                self.assertNotIn("SECRET_CANARY",raw)
                self.assertNotIn("utm_source",raw)
                self.assertNotIn("utm_campaign",raw)
            transfer(first,second,100,1)
            restored=SourceRecovery(second,REPORT_DATE,TOPIC,POLICY,101,1,now=lambda:NOW+timedelta(minutes=10))
            self.assertEqual(1,restored.restored_count)
            self.assertEqual(1,restored.metrics()["attempted_hash_only"])
            self.assertTrue(all("url" in row and "url_sha256" not in row for row in restored.search_history()))

    def test_seven_tracking_qualified_sources_restore_without_new_paid_research(self):
        with tempfile.TemporaryDirectory() as root:
            first,second = Path(root)/"first",Path(root)/"second"
            rec=SourceRecovery(first,REPORT_DATE,TOPIC,POLICY,100,1,now=lambda:NOW)
            sources=[doc(i,direct=i==7) for i in range(1,8)]
            tagged=copy.deepcopy(sources)
            for d in tagged:
                d["url"]+="?utm_source=chatgpt.com"
                d["document_url"]+="?utm_source=chatgpt.com"
            rec.record_qualified(tagged)
            from report_pipeline.source_documents import finalize_verified_documents
            rec.select(finalize_verified_documents(tagged))
            rec.finish(error=RuntimeError("writer blocked"))
            self.assertEqual(7,len(rec.entries))
            transfer(first,second,100,1)
            restored=SourceRecovery(second,REPORT_DATE,TOPIC,POLICY,101,1,now=lambda:NOW+timedelta(minutes=10))
            client=Mock()
            def fetch(batch,**kw):
                self.assertTrue(all("?" not in row["url"] for row in batch))
                return [copy.deepcopy(d) for c in batch for d in sources if c["url"]==d["url"]]
            with patch.object(gen,"retrieve_candidates",side_effect=fetch) as retrieve, \
                 patch.object(gen,"assess_source_documents") as assess:
                selected=gen.research_report_sources(client,REPORT_DATE,TOPIC["topic"],recovery=restored)
            self.assertEqual(6,len(selected))
            self.assertEqual(6,restored.reused_count)
            self.assertEqual(1,retrieve.call_count)
            client.responses.create.assert_not_called()
            assess.assert_not_called()

    def test_tracking_duplicate_is_not_retrieved_twice_and_blocked_url_not_sent_in_followup(self):
        client=Mock()
        def response(urls):
            return {"id":"mock","status":"completed","output":[{"type":"web_search_call","status":"completed",
                "action":{"type":"search","sources":[{"url":u,"type":"url"} for u in urls]}}]}
        client.responses.create.side_effect=[
            response(["https://example.org/1?utm_source=one","https://example.org/1?utm_source=two",
                      "https://example.org/2?token=SECRET_CANARY"]), response([])]
        fetched=[]
        def fetch(batch,**kwargs):
            fetched.extend(c["url"] for c in batch)
            return []
        from report_pipeline.source_evidence import EvidenceError
        with patch.object(gen,"retrieve_candidates",side_effect=fetch), \
             patch.object(gen,"discover_external_candidates",return_value=[]):
            with self.assertRaises(EvidenceError):
                gen.research_report_sources(client,REPORT_DATE,TOPIC["topic"])
        self.assertEqual(2,len(fetched))
        followup=json.loads(client.responses.create.call_args.kwargs["input"][1]["content"])
        self.assertEqual(["https://example.org/1"],followup["previously_attempted_urls"])
        self.assertNotIn("SECRET_CANARY",json.dumps(followup))


if __name__ == "__main__":
    unittest.main()
