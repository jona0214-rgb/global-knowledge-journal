"""Production workflow budget regression; no network/model calls."""
import os
import re
import unittest
from pathlib import Path
from unittest.mock import patch

from report_pipeline.review_budget import RunBudget, BudgetExceeded


class OperationalBudgetTests(unittest.TestCase):
    def test_workflow_headroom_for_observed_final_review(self):
        workflow = (Path(__file__).resolve().parents[1] / ".github/workflows/daily-report.yml").read_text()
        limit = re.search(r'^\s{6}REPORT_API_TOKEN_BUDGET: "(\d+)"$', workflow, re.M)
        self.assertIsNotNone(limit)
        self.assertEqual("800000", limit.group(1))
        # January 2 #327: 351,293 actual + 31,419 estimated + 60,000 reserve
        # failed before dispatch at the previous limit.
        with patch.dict(os.environ, {"REPORT_API_TOKEN_BUDGET": limit.group(1)}, clear=True):
            budget = RunBudget.from_env()
        self.assertEqual(800_000, budget.limit)
        self.assertEqual(60_000, budget.reserve)
        self.assertEqual(2100, budget.time_seconds)
        self.assertEqual(6, budget.max_repair_calls)
        self.assertEqual(2, budget.max_final_repair_calls)
        with patch.object(RunBudget, "estimate", return_value=31_419), patch.object(RunBudget, "used", return_value=351_293):
            with self.assertRaises(BudgetExceeded):
                RunBudget(limit=400_000).before("final_quality_review", {})
            budget.before("final_quality_review", {})
        with patch.object(RunBudget, "estimate", return_value=31_419), patch.object(RunBudget, "used", return_value=720_000):
            with self.assertRaises(BudgetExceeded):
                budget.before("final_quality_review", {})
        with patch.object(RunBudget, "used", return_value=800_001):
            with self.assertRaises(BudgetExceeded):
                budget.after("final_quality_review")
        # Local, non-workflow callers retain the previous conservative default.
        with patch.dict(os.environ, {}, clear=True):
            self.assertEqual(400_000, RunBudget.from_env().limit)
