import unittest
import json
import sys
from pathlib import Path
from copy import deepcopy

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
from report_pipeline.editorial_quality import diagnostics, compare, body_paragraphs, apply_copyedit
from evaluate_editorial import apply_trial

class EditorialQualityTest(unittest.TestCase):
    def test_metrics_normalized_and_empty(self):
        self.assertIsNone(diagnostics([])["mean_sentence_chars"])
        text=["이러한 설명이다. 따라서 다르다.", "이러한 상황이다."]
        result=diagnostics(text)
        self.assertEqual(3,result["sentences_approx"])
        self.assertEqual(2,result["connective_counts"]["이러한"])
        self.assertEqual(100,result["connectives_per_100_sentences"])

    def test_comparison_counts_numeric_changes(self):
        result=compare(["20세기에는 5%였다."],["21세기에는 6%였다."])
        self.assertEqual({"20":1,"5%":1},result["numeric_tokens_removed"])
        self.assertEqual({"21":1,"6%":1},result["numeric_tokens_added"])
        self.assertEqual({},compare(["1.2 값이다."],["값은 1.2이다."])["numeric_tokens_added"])

    def test_trial_preserves_original_and_sources_removes_stale_citations(self):
        a={"abstract":"초록","sections":[{"id":"01","body":["본문"],"source_keys":["source_1"]},{"id":"02","body":["유지"]}],"sources":[{"url":"https://example.org"}],"claim_citations":{"old":[]}}
        original=deepcopy(a)
        b=apply_trial(a,{"abstract":"다른 초록","sections":{"01":["편집 본문"]}})
        self.assertEqual(a,original)
        self.assertEqual(a["sources"],b["sources"])
        self.assertEqual(a["sections"][0]["source_keys"],b["sections"][0]["source_keys"])
        self.assertEqual(["유지"],body_paragraphs(b,{"02"}))
        self.assertNotIn("claim_citations",b)
        with self.assertRaises(ValueError): apply_trial(a,{"abstract":"다른 초록","sections":{"99":["오류"]}})

    def test_copyedit_restricts_fields_and_numeric_tokens(self):
        report={"abstract":"5% 증가","sections":[{"id":"01","body":["20세기 변화"],"source_keys":["source_1"]}],"sources":[{"url":"https://example.com"}]}
        revision={"abstract":"증가 폭은 5%","sections":{"01":["변화는 20세기에 있었다."]}}
        result=apply_copyedit(report,revision)
        self.assertEqual(report["sources"],result["sources"])
        self.assertEqual(report["sections"][0]["source_keys"],result["sections"][0]["source_keys"])
        self.assertEqual(report["abstract"],"5% 증가")
        with self.assertRaises(ValueError): apply_copyedit(report,{**revision,"sources":[]})
        with self.assertRaises(ValueError): apply_copyedit(report,{**revision,"abstract":"6% 증가"})
        with self.assertRaises(ValueError): apply_copyedit(report,{**revision,"sections":{"02":["20세기 변화"]}})

    def test_frozen_baseline_and_trials_reproduce_metrics(self):
        from evaluate_editorial import ROOT, SET
        expected=json.loads((SET/"metrics.json").read_text())
        self.assertEqual(10,len(expected["baseline"]))
        by_date={}
        for row in expected["baseline"]:
            path,=list((ROOT/"outputs").glob(row["date"]+"*_Report.json"))
            report=json.loads(path.read_text())
            self.assertEqual(row["metrics"],diagnostics(body_paragraphs(report)))
            by_date[row["date"]]=report
        trials=json.loads((SET/"trial_revisions.json").read_text())
        self.assertEqual(3,len(trials))
        for row,trial in zip(expected["pairs"],trials):
            a=by_date[trial["date"]]
            b=apply_trial(a,trial)
            ids=set(trial["sections"])
            actual=compare([a["abstract"]]+body_paragraphs(a,ids),[b["abstract"]]+body_paragraphs(b,ids))
            self.assertEqual(row["excerpt"],actual)
            self.assertEqual({},actual["numeric_tokens_added"])
            self.assertEqual({},actual["numeric_tokens_removed"])
            self.assertEqual(a["sources"],b["sources"])
            self.assertGreaterEqual(sum(map(len,body_paragraphs(b))),5000)
            self.assertEqual(len(b["sections"]),11)

if __name__=="__main__": unittest.main()
