"""Regression of one missing numeric citation link and reader language quality.
Synthetic semantic decisions are not live AI verdicts."""
import copy,json,sys,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
from report_pipeline.passage_index import PassageIndex,PassageChoices
from report_pipeline.source_documents import GAP
from report_pipeline.measurement_cards import candidates,decode_measurements,bind_inventory,approved_rows,report_occurrences
from report_pipeline.final_quality import decode_quality,required_checks,required_bindings,CHECKS,BINDINGS,REFS
from report_pipeline.reader_context import reader_diagnostics
from report_pipeline.korean_terms import normalize_korean_terms,bind_repair_glossary
from report_pipeline.editorial_quality import correct_known_reader_typos


def bind_test_dates(choices):
    rows=candidates(choices,limit_per_source=100)
    picks=[]
    for oid,c in rows.items():
        if c["quantity_type"]=="calendar_year" and c["value"] in {"2015","2018"}:
            if c["numeric_clause_id"] not in c["metric_clause_ids"]:continue
            picks.append({"occurrence_id":oid,"metric_clause_id":c["numeric_clause_id"],"metric_ko":None,
                "context_clause_id":None,"time_clause_id":c["numeric_clause_id"],"comparator_clause_id":None,"result_status":"observed"})
    good,bad=decode_measurements(picks,choices,rows)
    assert good and not bad,bad
    bind_inventory(choices.index,good)
    return approved_rows(choices)


def proposal(u,alias,cards):
    bindings={k:("r0" if k.startswith("report_") else alias) if k in required_bindings(u) else None for k in BINDINGS}
    return {"decision":"pass","checks":{k:"match" if k in required_checks(u) else "not_applicable" for k in CHECKS},
            "bindings":bindings,**dict(zip(REFS,[alias,None,None,None])),
            "quantity_bindings":{q:next(r["occurrence_id"] for r in cards if r["quantity_type"]==v["kind"] and r["value"]==v["value"]) for q,v in report_occurrences(u).items()}}

class ReaderLinkTests(unittest.TestCase):
    def setup_dates(self):
        doc={"title":"Survey method","url":"https://example.org/study","document_text":
             "The Canyon Reach 4 vegetation survey was performed in 2015 prior to restoration."+
             (" Other aspects of this study describe research conditions and methods in the valley."*8)+" The Canyon Reach 4 vegetation survey was performed in 2018 following restoration, using comparable transect methods."}
        other={"title":"Different reach","url":"https://example.org/other","document_text":"An unrelated river construction project was completed in 2018 following a flood; no vegetation survey was performed."}
        docs=[doc,other];idx=PassageIndex(docs);choices=PassageChoices(idx,idx.packet()[0]);cards=bind_test_dates(choices)
        u={"id":"section.04.0.2","group":"section.04.0","text":"식생조사는 2015년과 2018년에 실시됐다.","context":"복원 전후 관측","source_keys":["source_1","source_2"]}
        a=next(a for a,(key,_) in choices.lookup.items() if key=="source_1" and "2015" in choices.resolve(a).text)
        return docs,choices,u,a,cards

    def test_explicit_same_source_missing_link_code_derived(self):
        docs,ch,u,a,cards=self.setup_dates()
        row=proposal(u,a,[r for r in cards.values() if r["source_key"]=="source_1"])
        original=copy.deepcopy(row)
        good,bad,invalid=decode_quality({"units":{u["id"]:row}},ch,[u],docs,{u["id"]:{"kind":"fact"}})
        self.assertFalse(bad);self.assertFalse(invalid)
        g=good[u["id"]]
        self.assertEqual(1,g["derived_quantity_refs"])
        self.assertEqual(2,len(g["quantity_proofs"]))
        self.assertEqual(2,len(g["audit"]["anchors"]))
        self.assertEqual({p["passage_id"] for p in g["quantity_proofs"]},{p["passage_id"] for p in g["audit"]["anchors"]})
        self.assertEqual(original,row) # no model-field mutation
        self.assertEqual({"2015","2018"},{p["value"] for p in g["quantity_proofs"]})

    def test_no_new_source_no_guessed_id_and_negative_unchanged(self):
        docs,ch,u,a,cards=self.setup_dates()
        row=proposal(u,a,[r for r in cards.values() if r["source_key"]=="source_1"])
        q=next(k for k,v in report_occurrences(u).items() if v["value"]=="2018")
        row["quantity_bindings"][q]=next(r["occurrence_id"] for r in cards.values() if r["source_key"]=="source_2" and r["value"]=="2018")
        good,bad,invalid=decode_quality({"units":{u["id"]:row}},ch,[u],docs,{u["id"]:{"kind":"fact"}})
        self.assertFalse(good);self.assertEqual("quality_quantity_source_not_selected",invalid[u["id"]])
        row["quantity_bindings"][q]="unknown"
        self.assertEqual("quality_unknown_quantity_occurrence",decode_quality({"units":{u["id"]:row}},ch,[u],docs,{u["id"]:{"kind":"fact"}})[2][u["id"]])
        negative={"decision":"revise","reason":"wrong_number","detail":"2018년은 다른 사건의 일자"}
        good,bad,invalid=decode_quality({"units":{u["id"]:negative}},ch,[u],docs,{u["id"]:{"kind":"fact"}})
        self.assertFalse(good);self.assertFalse(invalid);self.assertEqual("wrong_number",bad[u["id"]]["code"])

    def test_not_a_blanket_bypass_of_other_reference_bindings(self):
        docs,ch,u,a,cards=self.setup_dates()
        row=proposal(u,a,[r for r in cards.values() if r["source_key"]=="source_1"])
        row["bindings"]["original_time_or_comparison"]=next(a for a,(k,_) in ch.lookup.items() if k=="source_2")
        good,bad,invalid=decode_quality({"units":{u["id"]:row}},ch,[u],docs,{u["id"]:{"kind":"fact"}})
        self.assertFalse(good);self.assertEqual("quality_binding_not_selected",invalid[u["id"]])

    def test_sentence_paraphrase_alert_survives_paragraph_padding(self):
        p="하천과 범람원 사이 물의 흐름이 다시 연결되면 하천변의 물리적 구조와 식생이 변화한다. 이러한 변화는 수변 생물이 서식할 수 있는 환경의 형성과 관련된다."
        q="하천과 범람원의 수계 연결 복원은 하천 주변의 물리적 환경과 식생 구성에 변화를 일으킨다. 왜냐하면, 개별 관측 지점에서 수위와 식물의 분포를 장기간 추적할 수 있기 때문이다. 비교 대상의 지질 특성이 다르면 자료 해석에도 서로 다른 조건을 따로 고려해야 한다."
        r={"sections":[{"id":"03-2","body":[p,q]}]}
        d=reader_diagnostics(r)
        self.assertEqual("section.03-2.1",d["candidate_sentence_pairs"][0]["field"])
        self.assertEqual(0,d["candidate_sentence_pairs"][0]["sentence"])
        self.assertTrue(d["language_candidates"])

    def test_typo_and_source_bound_names_preserve_originals_and_hashes(self):
        docs=[{"url":"https://example.org/study","title":"Canyon Reach 4 and Camp Polk Meadow","document_text":
               "Canyon Reach 4 and Camp Polk Meadow were distinct study reaches. The valley floor was restored. Other phrases include vegetation transect surveys."}]
        r={"sections":[{"id":"04","title":"사례","body":["습지고 기능 평가와 밸리 플로어의 구조를 살펴본다."]}],
            "term_box":{"items":[]},"tables":[{"id":"table_2","placement_hint":"04","title":"비교","headers":["Canyon Reach 4","Camp Polk Meadow"],"rows":[["습지고 기능","식생"]]}],
            "sources":[{"title":docs[0]["title"]}],"quotation":{"quote":"습지고 기능"},"_quality_audit":{},"claim_citations":{}}
        old=copy.deepcopy(r["sources"]);normalize_korean_terms(r,docs);correct_known_reader_typos(r)
        self.assertIn("계곡 바닥(valley floor)",r["sections"][0]["body"][0])
        self.assertIn("습지 기능",r["sections"][0]["body"][0])
        self.assertEqual(["캐니언 리치 4(Canyon Reach 4)","캠프 폴크 메도(Camp Polk Meadow)"],r["tables"][0]["headers"])
        self.assertEqual("습지 기능",r["tables"][0]["rows"][0][0])
        self.assertEqual(old,r["sources"]);self.assertEqual("습지고 기능",r["quotation"]["quote"])
        self.assertNotIn("_quality_audit",r);snapshot=copy.deepcopy(r)
        self.assertFalse(normalize_korean_terms(r,docs));self.assertFalse(correct_known_reader_typos(r));self.assertEqual(snapshot,r)

    def test_repair_glossary_source_check_and_merge(self):
        docs=[{"title":"Study title","document_text":"Canal restoration and vegetation transect surveys were conducted in this study."}]
        prior={"original":"Canal restoration","ko":"운하 복원","source_key":"source_1"}
        docs[0]["draft_presentation_glossary"]=[prior]
        accepted=bind_repair_glossary([{"original":"vegetation transect surveys","ko":"식생 측선 조사","source_key":"source_1"},
                        {"original":"invented name","ko":"허위 명칭","source_key":"source_1"}],docs)
        self.assertEqual(1,len(accepted));self.assertEqual([prior,*accepted],docs[0]["draft_presentation_glossary"])

if __name__=="__main__":unittest.main()
