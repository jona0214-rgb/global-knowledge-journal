import copy
from datetime import datetime, timedelta, timezone
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import generate_report as gen
import run_daily_report as runner
from report_pipeline.source_documents import finalize_verified_documents, GAP
from report_pipeline.source_evidence import EvidenceError
from report_pipeline.source_registry import (
    SourceRecovery, make_entry, reuse_entry, sha, REGISTRY, STATE, FILES, load_pair, public_url,
)
from report_pipeline.source_assessment import qualify_assessment
from restore_source_checkpoint import (
    trusted_run, artifact_candidate, restore_archive, restore_checkpoints, allowed_storage,
)

NOW = datetime(2026, 12, 29, 4, 0, tzinfo=timezone.utc)
TOPIC = {"topic": "Wetlands", "main_category": "자연·환경·지리", "mid_category": "Ecology", "sub_category": "Wetlands"}
POLICY = "1"*64
REPORT_DATE = "2026-12-29"


def doc(i, direct=False, *, changed=False):
    anchor = f"Original study {i}: seasonal observation of wetland ecology with documented results and limitations."
    body = anchor + " " + ("Different observations." if changed else "Additional observations.")
    return {"url": f"https://example.org/{i}", "document_url": f"https://example.org/{i}",
            "title": f"Wetlands Study {i}", "publisher": "Institute",
            "kind": "primary_research" if direct else "editorial_report", "scope": "Qualified scope.",
            "case_evidence": {"role":"firsthand", "name":"Wetland project 2026", "origin":"Institute"} if direct else {"role":"context", "name":"", "origin":""},
            "document_text": body, "document_sha256": sha(body), "document_metadata": {"citation_title": [f"Wetlands Study {i}"],
                "citation_journal_title": ["Institute"]}, "doi_check": {"status": "no_doi_found"},
            "qualification_anchor_start": 0, "qualification_anchor_end": len(anchor),
            "anchor_sha256": sha(anchor), "retrieved_at": NOW.isoformat()}


def archive_from(folder):
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for name in FILES:
            archive.writestr(name, (folder/name).read_bytes())
    return stream.getvalue()


def transfer(src, dest, run_id, attempt):
    data = archive_from(src/"upload")
    restore_archive(data, sha(data), dest/"restore"/f"run-{run_id}-{attempt}", run_id, attempt)


def candidates_response(ids):
    return {"id": "mock-research", "status": "completed", "output": [
        {"type": "web_search_call", "status": "completed", "action": {
            "type": "search", "sources": [{"url": f"https://example.org/{i}", "type": "url"} for i in ids]}}]}


class SourceRegistryTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.root = Path(self.folder.name)
        self.first, self.second = self.root/"first", self.root/"second"

    def checkpoint(self, docs, *, selected=None, now=NOW, run=100, attempt=1):
        first = SourceRecovery(self.first, REPORT_DATE, TOPIC, POLICY, run, attempt, now=lambda: now)
        first.record_qualified(docs)
        if selected is not None:
            first.select(selected)
        first.set_phase("writing")
        first.finish(error=RuntimeError("failed writer"), usage={"input_tokens":100, "output_tokens":10,
                       "total_tokens":110, "requests":2, "complete_response_usage":True})
        transfer(self.first, self.second, run, attempt)
        return first

    def recover(self, **kwargs):
        return SourceRecovery(self.second, kwargs.get("date", REPORT_DATE), kwargs.get("topic", TOPIC),
            kwargs.get("policy", POLICY), kwargs.get("run", 101), kwargs.get("attempt", 1),
            now=lambda: kwargs.get("now", NOW+timedelta(minutes=10)))

    def test_cache_hit_eleven_candidates_preserved_no_paid_search_or_qualification(self):
        docs = [doc(i, direct=i in (10,11)) for i in range(1,12)]
        initial = finalize_verified_documents(docs)
        self.checkpoint(docs, selected=initial)
        cache = self.recover()
        self.assertEqual(11, cache.restored_count)
        client = Mock()
        def retrieve(batch, **kwargs):
            self.assertTrue(all(c.get("title") == "" for c in batch))
            originals = [copy.deepcopy(d) for c in batch for d in docs if d["url"] == c["url"]]
            for d in originals:
                d["retrieved_at"] = (NOW+timedelta(minutes=10)).isoformat()
            return originals
        with patch.object(gen,"retrieve_candidates",side_effect=retrieve) as get, \
             patch.object(gen,"assess_source_documents") as assess:
            result = gen.research_report_sources(client, REPORT_DATE, TOPIC["topic"], recovery=cache)
        client.responses.create.assert_not_called()
        assess.assert_not_called()
        self.assertEqual(1, get.call_count)
        self.assertEqual(6, cache.reused_count)
        self.assertEqual(6, len(result))
        self.assertTrue(any(d["kind"]=="primary_research" for d in result))
        self.assertTrue(all(d["retrieved_at"] != NOW.isoformat() for d in result))
        self.assertEqual(11,len(cache.entries))
        cache.finish(usage={"input_tokens":20,"output_tokens":5,"total_tokens":25,"requests":1,"complete_response_usage":True})
        state=json.loads((self.second/"upload"/STATE).read_bytes())
        self.assertEqual(135,state["cumulative_usage"]["total_tokens"])
        self.assertEqual(2,len(state["usage_by_attempt"]))
        for filename in FILES:
            raw=(self.second/"upload"/filename).read_text()
            self.assertNotIn("document_text",raw)
            self.assertNotIn(docs[0]["document_text"],raw)
        self.assertEqual(6, state["cache"]["reused"])

    def test_direct_case_deficit_searches_only_missing_role(self):
        docs=[doc(i) for i in range(1,10)]
        self.checkpoint(docs)
        cache=self.recover()
        client=Mock()
        client.responses.create.return_value=candidates_response([10])
        direct=doc(10,direct=True)
        def fetch(batch,**kwargs):
            return [copy.deepcopy(d) for c in batch for d in docs+[direct] if c["url"] == d["url"]]
        with patch.object(gen,"retrieve_candidates",side_effect=fetch), \
             patch.object(gen,"assess_source_documents",side_effect=lambda c,t,d,**kw:d) as assess:
            result=gen.research_report_sources(client, REPORT_DATE, TOPIC["topic"], recovery=cache)
        self.assertEqual(9,cache.reused_count)
        self.assertEqual(1,client.responses.create.call_count)
        self.assertEqual([direct["url"]], [d["url"] for d in assess.call_args.args[2]])
        payload=json.loads(client.responses.create.call_args.kwargs["input"][1]["content"])
        self.assertIn("ONLY missing verified actual case evidence",payload["recovery"])
        self.assertEqual(6,len(result))
        self.assertTrue(any(d["kind"]=="primary_research" for d in result))
        self.assertEqual(10,len(cache.entries))

    def test_changed_original_is_requalified_and_unmodified_originals_are_not(self):
        docs=[doc(i,direct=i==6) for i in range(1,7)]
        self.checkpoint(docs,selected=docs)
        cache=self.recover()
        fresh=[doc(i,direct=i==6,changed=i==6) for i in range(1,7)]
        client=Mock()
        with patch.object(gen,"retrieve_candidates",side_effect=lambda batch,**kw:[
                 copy.deepcopy(d) for c in batch for d in fresh if d["url"]==c["url"]]), \
             patch.object(gen,"assess_source_documents",side_effect=lambda c,t,d,**kw:d) as assess:
            result=gen.research_report_sources(client,REPORT_DATE,TOPIC["topic"],recovery=cache)
        client.responses.create.assert_not_called()
        self.assertEqual(5,cache.reused_count)
        self.assertEqual(1,cache.changed_count)
        self.assertEqual([doc(6)["url"]],[d["url"] for d in assess.call_args.args[2]])
        self.assertEqual(fresh[-1]["document_sha256"],cache.entries[fresh[-1]["url"]]["document_sha256"])
        self.assertEqual(6,len(result))

    def test_unavailable_direct_source_not_restored_and_failure_remains_closed(self):
        docs=[doc(i,direct=i==6) for i in range(1,7)]
        self.checkpoint(docs,selected=docs)
        cache=self.recover()
        client=Mock()
        client.responses.create.return_value=candidates_response([])
        with patch.object(gen,"retrieve_candidates",side_effect=lambda batch,**kw:[
                 copy.deepcopy(d) for c in batch for d in docs[:-1] if d["url"]==c["url"]]), \
             patch.object(gen,"discover_external_candidates",return_value=[]), \
             patch.object(gen,"assess_source_documents") as assess:
            with self.assertRaisesRegex(EvidenceError,"실제 사례 후보 0개") as ex:
                gen.research_report_sources(client,REPORT_DATE,TOPIC["topic"],recovery=cache)
        self.assertEqual("source_gate_missing_count_and_direct",ex.exception.code)
        self.assertEqual(5,cache.reused_count)
        self.assertEqual(1,cache.unavailable_count)
        self.assertNotIn(docs[-1]["url"],cache.entries)
        self.assertEqual(2,client.responses.create.call_count)
        assess.assert_not_called()
        cache.finish(error=ex.exception,usage={})
        state=json.loads((self.second/"upload"/STATE).read_bytes())
        self.assertEqual("failed",state["phase"])
        self.assertEqual("source_pending",state["failed_stage"])
        self.assertTrue(state["missing_direct"])

    def test_wrong_topic_date_policy_expiry_and_integrity_discard(self):
        docs=[doc(1)]
        self.checkpoint(docs)
        for kw in ({"topic":{**TOPIC,"topic":"Different"}},{"date":"2026-12-28"},
                   {"policy":"2"*64},{"now":NOW+timedelta(days=4)}):
            with self.subTest(kw=kw):
                self.assertEqual(0,self.recover(**kw).restored_count)
        self.assertEqual(1,self.recover().restored_count)
        registry=self.second/"restore"/"run-100-1"/REGISTRY
        registry.write_bytes(registry.read_bytes()+b" ")
        self.assertEqual(0,self.recover().restored_count)

    def test_reject_doi_status_or_identity_or_anchor_mismatch(self):
        original=doc(1,True)
        entry=make_entry(original,NOW,100,1)
        self.assertIsNotNone(entry)
        self.assertIsNotNone(reuse_entry(entry,copy.deepcopy(original)))
        for altered in ("metadata","doi","anchor","body","redirect"):
            changed=copy.deepcopy(original); candidate=copy.deepcopy(entry)
            if altered=="metadata":
                changed["document_metadata"]["citation_journal_title"]=["Different"]
            elif altered=="doi":
                changed["doi_check"]={"status":"retracted","doi":"10.1000/test"}
            elif altered=="anchor":
                candidate["anchor_start"]+=1
            elif altered=="body":
                changed["document_text"] += "Changed."
            else:
                changed["document_url"]="https://example.org/different"
            with self.subTest(altered=altered):
                self.assertIsNone(reuse_entry(candidate,changed))

    def test_duplicate_original_does_not_satisfy_six_source_gate(self):
        docs=[doc(i,direct=i==6) for i in range(1,7)]
        duplicate=copy.deepcopy(docs[0])
        duplicate["url"]=docs[-1]["url"];duplicate["document_url"]=docs[-1]["document_url"]
        duplicate["kind"]="primary_research"
        docs[-1]=duplicate
        # A registry may contain mirrors, but freshly read original hashes still deduplicate.
        self.checkpoint(docs,selected=docs)
        cache=self.recover()
        client=Mock();client.responses.create.return_value=candidates_response([])
        with patch.object(gen,"retrieve_candidates",side_effect=lambda batch,**kw:[
                    copy.deepcopy(d) for c in batch for d in docs if c["url"]==d["url"]]), \
             patch.object(gen,"discover_external_candidates",return_value=[]):
            with self.assertRaisesRegex(EvidenceError,"적합 원문 5개"):
                gen.research_report_sources(client,REPORT_DATE,TOPIC["topic"],recovery=cache)

    def test_revalidation_and_fresh_search_share_retrieval_cap(self):
        docs=[doc(i) for i in range(1,13)]
        self.checkpoint(docs)
        cache=self.recover()
        client=Mock();client.responses.create.side_effect=[candidates_response(list(range(13,43))),
                                                          candidates_response(list(range(43,70)))]
        attempts=[]
        def fetch(batch,**kwargs):
            attempts.extend(c["url"] for c in batch)
            return [copy.deepcopy(d) for c in batch for d in docs if c["url"]==d["url"]]
        with patch.object(gen,"retrieve_candidates",side_effect=fetch), \
             patch.object(gen,"discover_external_candidates",return_value=[]):
            with self.assertRaises(EvidenceError):
                gen.research_report_sources(client,REPORT_DATE,TOPIC["topic"],recovery=cache)
        # The last six retrieval slots are reserved for the fallback when
        # no external candidate exists; do not fill them with generic URLs.
        self.assertEqual(30,len(attempts))
        self.assertEqual(len(attempts),len(set(attempts)))
        self.assertLessEqual(len(attempts),36)
        self.assertEqual(12,cache.revalidation_count)

    def test_metadata_only_record_and_unsafe_query_or_bad_anchor_rejected(self):
        original=doc(1)
        entry=make_entry(original,NOW,100,1)
        self.assertNotIn("scope",entry)
        self.assertNotIn(original["document_text"],json.dumps(entry))
        for url in ("https://example.org/a?token=secret","https://user:pass@example.org/","https://127.0.0.1/a","https://example.org:8080/a"):
            self.assertEqual("",public_url(url))
        invalid=copy.deepcopy(original);invalid["qualification_anchor_start"]=2
        self.assertIsNone(make_entry(invalid,NOW,100,1))

    def test_qualification_compact_view_anchor_is_mapped_to_full_original(self):
        original=doc(1)
        anchor=original["document_text"][:original["qualification_anchor_end"]]
        original["document_text"]="Opening context. "*100+anchor+" Closing."
        original["document_sha256"]=sha(original["document_text"])
        view={**original,"document_text":anchor}
        verdict={"sources":[{"index":0,"kind":"primary_research","publisher":"Institute","scope":"Relevant",
                              "reason":"accepted","anchor":anchor}]}
        qualified,_,_=qualify_assessment([original],[view],verdict)
        self.assertEqual(1,len(qualified))
        out=qualified[0]
        self.assertEqual(original["document_text"].index(anchor),out["qualification_anchor_start"])
        self.assertEqual(anchor,out["document_text"][out["qualification_anchor_start"]:out["qualification_anchor_end"]])

    def test_older_snapshot_not_resurrected_after_newer_explicit_invalidation(self):
        docs=[doc(1),doc(2)]
        self.checkpoint(docs)
        cache=self.recover(run=101)
        cache.revalidated(cache.entries[docs[0]["url"]],None)
        cache.finish(error=EvidenceError("unavailable"),usage={"input_tokens":50,"output_tokens":10,"total_tokens":60,"requests":1})
        third=self.root/"third"
        transfer(self.first,third,100,1)
        transfer(self.second,third,101,1)
        restored=SourceRecovery(third,REPORT_DATE,TOPIC,POLICY,102,1,now=lambda:NOW+timedelta(minutes=20))
        self.assertNotIn(docs[0]["url"],restored.entries)
        self.assertIn(docs[1]["url"],restored.entries)
        state=json.loads((third/"upload"/STATE).read_bytes())
        self.assertEqual(170,state["cumulative_usage"]["total_tokens"])
        self.assertEqual(2,len(state["usage_by_attempt"]))

    def test_runner_failure_writes_failed_stage_and_checkpoint_without_publication(self):
        root=self.root/"runner-temp";root.mkdir()
        path=root/"recovery"
        env={"RUNNER_TEMP":str(root),"REPORT_SOURCE_RECOVERY_DIR":str(path),
             "GITHUB_RUN_ID":"500","GITHUB_RUN_ATTEMPT":"1","GITHUB_REF":"refs/heads/main",
             "GITHUB_EVENT_NAME":"schedule","REPORT_DATE":REPORT_DATE,"REPORT_SKIP_EXISTING_DATE":"0"}
        with patch.dict(os.environ,env), patch.object(runner,"load_json",return_value={}), \
             patch.object(runner,"select_topic",return_value=TOPIC), \
             patch.object(gen,"generate_report",side_effect=EvidenceError("source missing")), \
             patch.object(runner,"save_render_publish_report") as publish:
            with self.assertRaises(EvidenceError):
                runner.run_api(REPORT_DATE)
        publish.assert_not_called()
        state=json.loads((path/"upload"/STATE).read_bytes())
        self.assertEqual("failed",state["phase"])
        self.assertEqual("source_pending",state["failed_stage"])
        self.assertEqual("EvidenceError",state["error_type"])


class ArtifactTrustTests(unittest.TestCase):
    def test_trusted_main_and_prior_attempt_only(self):
        repo="owner/repo"
        run={"id":123,"workflow_id":99,"head_branch":"main","event":"schedule","status":"completed",
             "repository":{"full_name":repo},"head_repository":{"full_name":repo},"run_attempt":3}
        self.assertTrue(trusted_run(run,repo,99,123))
        for patching in ({"head_branch":"dev"},{"event":"pull_request"},{"head_repository":{"full_name":"fork/repo"}},{"workflow_id":98}):
            self.assertFalse(trusted_run({**run,**patching},repo,99,123))
        artifact={"id":55,"name":"journal-source-state-123-2","size_in_bytes":100,"expired":False,
                  "digest":"sha256:"+"a"*64,"workflow_run":{"id":123,"head_branch":"main"}}
        self.assertEqual((2,"a"*64),artifact_candidate(artifact,run,123,3))
        for update in ({"name":"journal-source-state-123-3"},{"name":"journal-source-state-122-2"},
                       {"expired":True},{"digest":""},{"workflow_run":{"id":124,"head_branch":"main"}}):
            self.assertIsNone(artifact_candidate({**artifact,**update},run,123,3))
        self.assertTrue(allowed_storage("https://example.blob.core.windows.net/archive?sig=1"))
        self.assertFalse(allowed_storage("https://evil.example/archive"))
        self.assertFalse(allowed_storage("http://example.blob.core.windows.net/archive"))

    def test_zip_traversal_extra_member_digest_and_oversize_rejected(self):
        with tempfile.TemporaryDirectory() as temp:
            target=Path(temp)/"restore"
            stream=io.BytesIO()
            with zipfile.ZipFile(stream,"w") as z:
                z.writestr("../source_registry.json","{}")
                z.writestr(STATE,"{}")
            data=stream.getvalue()
            with self.assertRaisesRegex(ValueError,"members"):
                restore_archive(data,sha(data),target,1,1)
            with self.assertRaisesRegex(ValueError,"digest"):
                restore_archive(data,"a"*64,target,1,1)
            self.assertFalse(target.exists())

    def test_restore_downloads_only_trusted_workflow_metadata(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp)
            prior=SourceRecovery(root/"p",REPORT_DATE,TOPIC,POLICY,123,1,now=lambda:NOW)
            prior.record_qualified([doc(1)])
            archive=archive_from(root/"p"/"upload")
            repo="owner/repo"
            run={"id":123,"workflow_id":99,"head_branch":"main","event":"schedule","status":"in_progress",
                 "repository":{"full_name":repo},"head_repository":{"full_name":repo},"run_attempt":2}
            bad_run={**run,"id":124,"event":"pull_request","status":"completed"}
            artifact={"id":55,"name":"journal-source-state-123-1","size_in_bytes":len(archive),"expired":False,
                      "digest":"sha256:"+sha(archive),"workflow_run":{"id":123,"head_branch":"main"}}
            client=Mock()
            client.get.side_effect=[{"id":99,"path":".github/workflows/daily-report.yml"},
                                    {"workflow_runs":[bad_run,run]},{"artifacts":[artifact]}]
            client.download.return_value=archive
            self.assertEqual(1,restore_checkpoints(client,repo,123,2,root/"q"/"restore"))
            client.download.assert_called_once_with(55)
            restored=SourceRecovery(root/"q",REPORT_DATE,TOPIC,POLICY,123,2,now=lambda:NOW)
            self.assertEqual(1,restored.restored_count)


if __name__ == "__main__":
    unittest.main()
