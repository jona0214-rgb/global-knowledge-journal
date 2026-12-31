"""Named activity state regression and cross-domain controls.
Synthetic different-topic fixtures; no paid API. False model passes are
deliberately forced to test the independent guard."""
import copy,sys,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
from report_pipeline.event_cards import ReportPassageIndex
from report_pipeline.passage_index import PassageChoices,UnsupportedEvidenceError
from report_pipeline.source_fact_cards import revalidate_cards,bind_subject_identities
from report_pipeline.status_cards import source_status_cards,report_status,status_candidates,status_payload,check_status,verify_status_proofs
from report_pipeline.final_quality import decode_quality,audit_packet,quality_manifest
from report_pipeline.source_evidence import EvidenceError
from test_final_quality import fake_quality_row

def doc(title,text,url="https://example.org/project"):
    return {"title":title,"publisher":"Fixture institution","kind":"html","url":url,"document_text":text,"retrieved_at":"2026-12-31T00:00:00Z"}

def setup(docs,names):
    idx=ReportPassageIndex(docs)
    cards={f"source_{i+1}":{"url":d["url"],"named_subject_original":name,"named_subject_ko":ko,"facets":{}} for i,(d,(name,ko)) in enumerate(zip(docs,names))}
    bind_subject_identities(idx,revalidate_cards(idx,cards))
    assert all(d.get("draft_subject_identity",{}).get("named_subject_original") for d in docs)
    return idx,PassageChoices(idx,idx.packet()[0])

def u(text,keys=None,group="section.05.0",context="",asof="2026-12-31"):
    return {"id":group+".0","group":group,"text":text,"source_keys":keys or ["source_1"],"context":context,"report_as_of":asof}

def verdict(idx,ch,docs,unit,want_alias=None):
    alias=want_alias or next(iter(ch.lookup))
    row=fake_quality_row(unit,alias)
    return decode_quality({"units":{unit["id"]:row}},ch,[unit],docs,{unit["id"]:{"kind":"fact"}})

class StatusProofTests(unittest.TestCase):
    def test_original_completion_blocks_false_model_pass(self):
        # Source-derived fixture of official Prime Hook status; surrounding
        # explanatory sentences are synthetic rather than the private report.
        d=doc("Marsh Restoration at Prime Hook National Wildlife Refuge",
              "Marsh Restoration at Prime Hook National Wildlife Refuge. Status Completed. The marsh restoration at Prime Hook National Wildlife Refuge, completed in 2016, repaired coastal damage. Follow-up monitoring continued after construction.")
        idx,ch=setup([d],[("Prime Hook National Wildlife Refuge","프라임 훅 국립야생동물 보호구역")])
        cards=source_status_cards(idx,"source_1")
        self.assertTrue(any(c["state"]=="completed" and c["phase"]=="construction" and c["year"]==2016 for c in cards),cards)
        wrong=u("프라임 훅 복원 공사는 현재 진행 중이다.")
        self.assertEqual("ongoing",report_status(wrong)["state"])
        good,bad,invalid=verdict(idx,ch,[d],wrong)
        self.assertFalse(good or invalid);self.assertEqual("claim_activity_status_conflict",bad[wrong["id"]]["code"])
        valid=u("프라임 훅 복원 공사는 완료됐다.")
        good,bad,invalid=verdict(idx,ch,[d],valid)
        self.assertTrue(good,(bad,invalid))
        record=good[valid["id"]]
        self.assertEqual("completed",record["status_proofs"][0]["state"])
        anchors={a["passage_id"]:a for a in record["audit"]["anchors"]}
        verify_status_proofs(valid,record["status_proofs"],anchors)
        corrupt=copy.deepcopy(record["status_proofs"]);corrupt[0]["state"]="ongoing"
        with self.assertRaises(EvidenceError):verify_status_proofs(valid,corrupt,anchors)

    def test_architecture_construction_not_operation(self):
        d=doc("Solar Library Construction Project","Solar Library construction was completed in 2018. The Solar Library operation is ongoing. The building is used for educational activities.")
        idx,ch=setup([d],[("Solar Library","솔라 도서관")])
        for text,block in [("솔라 도서관 공사는 현재 진행 중이다.",True),
                           ("솔라 도서관 운영은 현재 진행 중이다.",False),
                           ("솔라 도서관 공사는 완료되었다.",False),
                           ("솔라 도서관 추가 공사는 현재 진행 중이다.",False),
                           ("솔라 도서관 공사는 2017년 당시 진행 중이었다.",False)]:
            unit=u(text)
            try:check_status(unit,ch,{next(iter(ch.lookup))})
            except UnsupportedEvidenceError as e:
                self.assertTrue(block,(text,e.code))
            else:self.assertFalse(block,text)

    def test_research_recruitment_and_analysis_are_distinct(self):
        d=doc("Atlas Trial Recruitment Results","Atlas Trial recruitment was completed in 2023. The Atlas Trial research is ongoing. Assessment continues in a separate analysis phase.")
        idx,ch=setup([d],[("Atlas Trial","아틀라스 시험")])
        self.assertTrue(any(c["phase"]=="recruitment" and c["state"]=="completed" for c in source_status_cards(idx,"source_1")))
        for text,block in [("아틀라스 시험 모집은 현재 진행 중이다.",True),
                           ("아틀라스 시험 연구는 현재 진행 중이다.",False),
                           ("아틀라스 시험 모집은 종료됐다.",False)]:
            try:check_status(u(text),ch,{next(iter(ch.lookup))})
            except UnsupportedEvidenceError:self.assertTrue(block,text)
            else:self.assertFalse(block,text)

    def test_policy_approval_and_implementation(self):
        d=doc("River Act Policy Adoption","The River Act adoption was completed in 2020. River Act implementation is ongoing in multiple municipalities.")
        idx,ch=setup([d],[("River Act","리버 법안")])
        for text,block in [("리버 법안 채택은 현재 진행 중이다.",True),("리버 법안 시행은 진행 중이다.",False)]:
            try:check_status(u(text),ch,{next(iter(ch.lookup))})
            except UnsupportedEvidenceError:self.assertTrue(block,text)
            else:self.assertFalse(block,text)

    def test_no_veto_from_uncited_candidate_or_different_case(self):
        a=doc("Solar Library Construction Project","Solar Library construction was completed in 2018. The facility is now operating.","https://example.org/a")
        b=doc("Valley Library Construction Project","Valley Library construction is ongoing. The work concerns a different named building.","https://example.org/b")
        idx,ch=setup([a,b],[("Solar Library","솔라 도서관"),("Valley Library","밸리 도서관")])
        by={k:next(a for a,(key,_) in ch.lookup.items() if key==k) for k in idx.documents}
        self.assertEqual(1,len(status_candidates(idx,u("밸리 도서관 공사는 진행 중이다.",list(by)),{"source_2"})))
        check_status(u("밸리 도서관 공사는 진행 중이다.",list(by)),ch,{by["source_2"]})
        check_status(u("솔라 도서관 공사는 현재 진행 중이다.",list(by)),ch,{by["source_2"]})
        with self.assertRaises(UnsupportedEvidenceError):check_status(u("솔라 도서관 공사는 현재 진행 중이다.",list(by)),ch,{by["source_1"]})

    def test_negation_prediction_and_subphase_not_current_completion(self):
        for original in [
            "Solar Library construction was not completed in 2021. Work was postponed pending additional permission.",
            "Solar Library construction is expected to be completed in 2027. The planned dates are estimates.",
            "Solar Library construction phase 1 was completed in 2022. Solar Library construction phase 2 is ongoing.",
            "Unlike Solar Library, the nearby library construction was completed in 2021."]:
            idx,ch=setup([doc("Solar Library Construction",original)],[("Solar Library","솔라 도서관")])
            check_status(u("솔라 도서관 공사는 현재 진행 중이다."),ch,{next(iter(ch.lookup))})

    def test_original_states_conflict_and_old_referenced_date(self):
        d=doc("Solar Library Construction","Solar Library construction was completed in 2020. Solar Library construction is ongoing. Official phase details are ambiguous.")
        idx,ch=setup([d],[("Solar Library","솔라 도서관")])
        check_status(u("솔라 도서관 공사는 현재 진행 중이다."),ch,{next(iter(ch.lookup))})
        # Official future completion must not be projected backward.
        d=doc("Solar Library Construction","Solar Library construction was completed in 2025. The Solar Library is now open to visitors.")
        idx,ch=setup([d],[("Solar Library","솔라 도서관")])
        check_status(u("솔라 도서관 공사는 현재 진행 중이다.",asof="2024-12-31"),ch,{next(iter(ch.lookup))})

    def test_source_status_route_is_visible_even_if_different_prior_anchor(self):
        d=doc("Solar Library Construction","Solar Library design documents describe local building requirements. "+"Background context and engineering discussion. "*30+"Solar Library construction was completed in 2018. The facility is now open.")
        idx,ch=setup([d],[("Solar Library","솔라 도서관")])
        v=u("솔라 도서관 공사는 진행 중이다.")
        prior={v["id"]:{"kind":"fact","anchors":[{"source_key":"source_1","passage_id":idx.by_source["source_1"][0].id}]}}
        choices=PassageChoices(idx,audit_packet(idx,[v],prior))
        self.assertTrue(status_payload(choices,[v])[v["id"]])
        with self.assertRaises(UnsupportedEvidenceError):check_status(v,choices,{next(iter(choices.lookup))})

    def test_table_status_heading_and_anaphora(self):
        d=doc("Solar Library Construction","Solar Library construction was completed in 2018. Solar Library operation is ongoing. Design notes are available.")
        idx,ch=setup([d],[("Solar Library","솔라 도서관")])
        a=next(iter(ch.lookup))
        v=u("솔라 도서관 | 진행 중",group="table.table_1.0",context="사례 비교 | 사업명 | 공사 상태")
        self.assertEqual("construction",report_status(v)["phase"])
        with self.assertRaises(UnsupportedEvidenceError):check_status(v,ch,{a})
        v=u("이 사업의 공사는 현재 진행 중이다.");v["antecedent"]="솔라 도서관 프로젝트의 설계 배경이다."
        with self.assertRaises(UnsupportedEvidenceError):check_status(v,ch,{a})
        v=u("솔라 도서관 | 진행 중",group="table.table_1.0",context="사례 비교 | 사업명 | 운영 상태")
        check_status(v,ch,{a})

    def test_current_explicit_page_ongoing_not_completed(self):
        d=doc("Solar Library Construction","Solar Library Construction. Status In Progress. The project concerns the construction of a new library building.")
        idx,ch=setup([d],[("Solar Library","솔라 도서관")])
        with self.assertRaises(UnsupportedEvidenceError):check_status(u("솔라 도서관 공사는 완료됐다."),ch,{next(iter(ch.lookup))})
        # Earlier as-of dates cannot be inferred from a later status label.
        check_status(u("솔라 도서관 공사는 완료됐다.",asof="2025-12-31"),ch,{next(iter(ch.lookup))})
