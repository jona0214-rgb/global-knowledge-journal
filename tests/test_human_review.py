import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
from types import SimpleNamespace
import zipfile

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
from report_pipeline import human_review as hr
from report_pipeline.error_review import checkpoint
from report_pipeline.passage_index import PassageIndex, PassageChoices, ReviewResponseError
from summarize_human_review import summarize, expected

DOC={"url":"https://example.org/original", "publisher":"Example", "title":"Synthetic source",
     "document_text":"Synthetic private excerpt: researchers observed a 29.8% increase under study conditions, not an actual published result.",
     "kind":"primary_research"}
UNIT={"id":"section.01.0.0","group":"section.01.0","text":"약 30% 증가했다.","context":"가상의 시험 문맥.","source_keys":["source_1"]}
OP={"run_id":"325","run_attempt":"1","kind":"generation","selected_date":"2027-01-01","topic":"모의 리포트",
    "status":"failed","reason_code":"choice_no_allowed_source","failure_stage":"repair","failure_field":"",
    "api_usage":{"totals":{"total_tokens":123}}}
REPORT={"title":"모의 리포트","date":"2027-01-01","sections":[{"id":"01","label":"01","title":"개념","body":["약 30% 증가했다."],"source_keys":["source_1"]}],
        "sources":[{"title":"Synthetic source","publisher":"Example","url":"https://example.org/original"}]}

def fixture(folder, *, encrypt=""):
    index=PassageIndex([DOC])
    choices=PassageChoices(index,index.packet()[0])
    alias=next(iter(choices.lookup))
    passed_unit={**UNIT,"id":"section.01.0.1","text":"가상 시험이다."}
    with patch.dict(os.environ,{"REPORT_ERROR_REVIEW_DIR":str(folder)}):
        checkpoint(REPORT,"review")
        hr.claim_batch([UNIT,passed_unit],choices,{"claims":{
            UNIT["id"]:{"status":"unsupported","reason_code":"claim_numeric_mismatch","kind":"fact","detail":"Private reviewer detail", "passage_ids":[alias]},
            passed_unit["id"]:{"status":"supported","reason_code":"none","kind":"fact","detail":"","passage_ids":[alias]}
        }},SimpleNamespace(unresolved={UNIT["id"]:{"code":"claim_numeric_mismatch","classification":"semantic","detail":"Private reviewer detail"}},
                          passed={passed_unit["id"]:{"verdict":"supported","anchors":[{"passage_id":next(iter(choices.shown))}]}}),
                         stage="claim_review",model="fixture")
        hr.repair_schema_error("section.01.0",{"value":UNIT["text"],"context":"test","source_keys":[]},choices,ReviewResponseError("choice_no_allowed_source"))
        hr.repair_change("section.01.0",{"value":UNIT["text"],"source_keys":["source_1"]},choices,"약 29.8% 증가했다.","applied_pending_review",{"passage_ids":[alias]})
        hr.finalize(folder,OP,certificate=encrypt)
    return json.loads((Path(folder)/"human-review-public/manifest.json").read_text())

def labels(packet, verdict="PASS", cid=None, at="2027-01-01T04:00:00+00:00"):
    c=next(c for c in packet["cases"] if c["case_id"]==cid) if cid else next(c for c in packet["cases"] if c["status"]=="rejected")
    return {"schema":"journal-human-labels-v1","packet_id":packet["packet_id"],"run_id":packet["run_id"],
            "run_attempt":packet["run_attempt"],"exported_at":at,
            "labels":[{**expected(c),"human":{"verdict":verdict,"error_type":"FALSE_POSITIVE","severity":"MINOR",
                     "action":"KEEP","comment":"의미 일치","suggested_text":"","reviewed_at":at}}]}

class HumanReviewTests(unittest.TestCase):
    def test_observation_packet_sanitizes_originals_and_preserves_locations(self):
        with tempfile.TemporaryDirectory() as d:
            public=fixture(Path(d))
            private=json.loads((Path(d)/"human-review-private/manifest.json").read_text())
            self.assertEqual(public["packet_id"],private["packet_id"])
            self.assertEqual(public["control_count"],1)
            self.assertEqual(public["trace_events"],4)
            rejected=next(r for r in public["cases"] if r["status"]=="rejected")
            self.assertEqual(rejected["field"],UNIT["id"]);self.assertEqual(rejected["claim"],UNIT["text"])
            self.assertEqual(rejected["sources"][0]["url"],DOC["url"])
            self.assertTrue(rejected["evidence"]["selected_passage_ids"])
            self.assertTrue(rejected["evidence"]["passage_previews"][0]["sha256"])
            schema=next(r for r in public["cases"] if r["stage"]=="repair_schema")
            self.assertEqual(schema["ai_status"],"not_called")
            self.assertEqual(schema["field"],"section.01.0")
            self.assertEqual(schema["evidence"]["offered_passage_ids"],[])
            self.assertEqual(next(r for r in public["cases"] if r["stage"]=="repair")["after_text"],"약 29.8% 증가했다.")
            pub=(Path(d)/"human-review-public/review.html").read_text()
            pri=(Path(d)/"human-review-private/review.html").read_text()
            for private_text in ("Synthetic private excerpt","Private reviewer detail"):
                self.assertNotIn(private_text,pub);self.assertNotIn(private_text,json.dumps(public))
                self.assertIn(private_text,pri)
            self.assertFalse(public["private_encrypted"])
            self.assertFalse((Path(d)/"human-review-public/review-private.cms").exists())
            self.assertEqual(set(p.name for p in (Path(d)/"human-review-public").iterdir()),{"review.html","manifest.json"})
    def test_encrypted_private_roundtrip(self):
        with tempfile.TemporaryDirectory() as d:
            d=Path(d); key=d/"key.pem"; cert=d/"cert.pem"
            subprocess.run(["openssl","req","-x509","-newkey","rsa:2048","-nodes","-keyout",str(key),"-out",str(cert),"-days","1","-subj","/CN=synthetic"],check=True,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
            packet=fixture(d,encrypt=cert.read_text())
            self.assertTrue(packet["private_encrypted"])
            out=d/"decrypted.zip"
            subprocess.run(["openssl","cms","-decrypt","-binary","-inform","DER","-in",str(d/"human-review-public/review-private.cms"),"-recip",str(cert),"-inkey",str(key),"-out",str(out)],check=True)
            with zipfile.ZipFile(out) as z:
                self.assertEqual(set(z.namelist()),{"review.html","manifest.json"})
                p=json.loads(z.read("manifest.json"));self.assertEqual(p["packet_id"],packet["packet_id"]);self.assertIn("Synthetic private excerpt",z.read("review.html").decode())
    def test_no_draft_and_skip(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertTrue(hr.finalize(d,OP))
            p=json.loads((Path(d)/"human-review-public/manifest.json").read_text());self.assertEqual(len(p["cases"]),1)
            self.assertEqual(p["cases"][0]["status"],"operation_failure")
            self.assertIn("실제 초안 미생성",(Path(d)/"human-review-public/review.html").read_text())
        with tempfile.TemporaryDirectory() as d:
            self.assertFalse(hr.finalize(d,{"status":"skipped"}));self.assertFalse((Path(d)/"human-review-public").exists())
    def test_label_integrity_revisions_and_denominators(self):
        with tempfile.TemporaryDirectory() as d:
            p=fixture(Path(d)); first=labels(p); newer=labels(p,"FAIL",at="2027-01-01T05:00:00+00:00")
            result=summarize([p],[first,first,newer]);self.assertEqual(result["labeled_cases"],1);self.assertEqual(result["label_revisions"],2)
            self.assertEqual(result["agreement_pipeline"]["rejected_and_error"],1)
            self.assertEqual(result["agreement_pipeline"]["overblocking_pct_of_reviewed_rejections"],0)
            self.assertIsNone(result["agreement_pipeline"]["missed_error_pct_of_reviewed_supports"])
            supported=next(c for c in p["cases"] if c["status"]=="supported")
            result=summarize([p],[first,labels(p,"FAIL",cid=supported["case_id"])])
            self.assertEqual(result["agreement_pipeline"]["rejected_but_acceptable"],1)
            self.assertEqual(result["agreement_pipeline"]["supported_but_error"],1)
            system=next(c for c in p["cases"] if c["status"]=="system_error")
            result=summarize([p],[labels(p,"SYSTEM_ERROR",cid=system["case_id"])])
            self.assertIsNone(result["agreement_pipeline"]["overblocking_pct_of_reviewed_rejections"])
            first["labels"][0]["claim"]="tampered"
            with self.assertRaises(ValueError):summarize([p],[first])
            with self.assertRaises(ValueError):summarize([p],[{**newer,"packet_id":"wrong"}])
    def test_capture_is_best_effort(self):
        with tempfile.TemporaryDirectory() as d,patch.dict(os.environ,{"REPORT_ERROR_REVIEW_DIR":d}):
            with patch.object(hr,"_append",side_effect=OSError("never expose")):
                hr.repair_schema_error("section.01.0",{"value":"sample","source_keys":[]},None,ReviewResponseError("choice_no_allowed_source"))

if __name__=="__main__":
    unittest.main()
