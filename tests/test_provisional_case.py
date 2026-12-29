import os
from pathlib import Path
import sys
import unittest
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
from report_pipeline.provisional_case import BRANCH, enabled
from report_pipeline.source_documents import finalize_verified_documents, EvidenceError
from report_pipeline.passage_index import PassageIndex, PLAN_FIELDS, validate_plan, ReviewResponseError
from test_source_registry import doc

ENV = {"REPORT_PROVISIONAL_CASE":"1", "GITHUB_REF":BRANCH,
       "GITHUB_EVENT_NAME":"push", "GITHUB_RUN_ATTEMPT":"1", "REPORT_DATE":"2026-12-29"}

class ProvisionalTests(unittest.TestCase):
    def test_exact_guard(self):
        with patch.dict(os.environ, ENV, clear=True):
            self.assertTrue(enabled())
            for key,value in ENV.items():
                with patch.dict(os.environ,{key:"other"}):
                    self.assertFalse(enabled())
    def test_case_only_relaxation(self):
        docs=[doc(i) for i in range(1,7)]
        with patch.dict(os.environ,ENV,clear=True):
            self.assertEqual(6,len(finalize_verified_documents(docs)))
            with self.assertRaises(EvidenceError):
                finalize_verified_documents(docs[:5])
            index=PassageIndex(docs)
            _,shown=index.packet()
            plan={"fields":{f:{"focus":"Evidence-based content","anchors":[{"source_key":k,"passage_id":index.by_source[k][0].id}]} for i,f in enumerate(PLAN_FIELDS) for k in [f"source_{i%6+1}"]}}
            validate_plan(plan,index,shown)
            plan["fields"]["04"]["anchors"][0]["passage_id"]="invented"
            with self.assertRaises(ReviewResponseError):
                validate_plan(plan,index,shown)
        with patch.dict(os.environ,{},clear=True):
            with self.assertRaises(EvidenceError):
                finalize_verified_documents(docs)
