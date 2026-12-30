"""Explicit relation guard regressions. Synthetic model decisions, no API."""
import copy,sys,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
from report_pipeline.passage_index import PassageIndex,PassageChoices
from report_pipeline.relation_proof import report_relations,extract_sentence,relation_payload,relation_passage_ids,writer_relation_cards
from report_pipeline.final_quality import decode_quality,quality_schema,audit_packet,verify_quality_manifest
from report_pipeline.source_evidence import EvidenceError
from test_final_quality import fake_quality_row,scope_fixture,model_response
from unittest.mock import Mock,patch
import generate_report as gen
import json

# Exact short original line publicly available in the study (MDPI Land 15/3/500).
STAGE="It is important to note that Stage 0 is a restoration target, not a method."
def docs_for(*texts):
    return [{"title":f"Fixture {i}","publisher":"Fixture","url":f"https://example.org/{i}","document_text":t} for i,t in enumerate(texts,1)]

def make(text):
    docs=docs_for(text);idx=PassageIndex(docs);p,_=idx.packet();return docs,idx,PassageChoices(idx,p)

def unit(text,keys=None):
    return {"id":"section.04.0.0","group":"section.04.0","text":text,"context":"개념 정의","source_keys":keys or ["source_1"]}

def attempt(docs,ch,u,alias):
    row=fake_quality_row(u,alias)
    good,bad,invalid=decode_quality({"units":{u["id"]:row}},ch,[u],docs,{u["id"]:{"kind":"fact"}})
    return good,bad,invalid

class RelationTests(unittest.TestCase):
    def test_stage_definition_and_negation_independent_of_model_pass(self):
        docs,idx,ch=make(STAGE+" The restoration can be achieved by different approaches.")
        u=unit("스테이지 0(Stage 0)는 하나의 특정 시공 기법이다.")
        alias=next(iter(ch.lookup))
        source=relation_payload(ch,[u])[u["id"]]["original_relation_cards"]
        self.assertEqual([("method","negated")],[(x["role"],x["polarity"]) for x in source])
        good,bad,invalid=attempt(docs,ch,u,alias)
        self.assertFalse(good or invalid);self.assertEqual("claim_relation_contradiction",bad[u["id"]]["code"])
        # The schema still lets the model decide pass/revise; the independent
        # deterministic guard blocks a false semantic pass.
        self.assertIn("anyOf",quality_schema(ch,[u])["properties"]["units"]["properties"][u["id"]])
        good,bad,invalid=attempt(docs,ch,unit("스테이지 0(Stage 0)는 하나의 특정 시공 기법이 아니라 복원 목표 상태다."),alias)
        self.assertFalse(bad or invalid)
        p=good[u["id"]]["relation_proofs"]
        self.assertEqual([("method","negated","explicit_bound"),("target","affirmed","explicit_bound")],[(x["role"],x["polarity"],x["mode"]) for x in p])

    def test_other_subject_does_not_inherit_the_negation(self):
        docs,idx,ch=make("Alpha is a target, not a method. Beta is a method used to achieve the target. The study compares both concepts.")
        b=unit("베타(Beta)는 구현 방법이다.")
        good,bad,invalid=attempt(docs,ch,b,next(iter(ch.lookup)))
        self.assertFalse(bad or invalid)
        self.assertEqual("explicit_bound",good[b["id"]]["relation_proofs"][0]["mode"])
        g=unit("알파(Alpha)는 구현 방법이다.")
        good,bad,invalid=attempt(docs,ch,g,next(iter(ch.lookup)))
        self.assertFalse(good or invalid);self.assertEqual("claim_relation_contradiction",bad[g["id"]]["code"])

    def test_exact_subject_not_substring_of_named_concept(self):
        docs,idx,ch=make(STAGE+" Stage 0 restoration is an approach to recovering stream functions.")
        u=unit("스테이지 0 복원(Stage 0 restoration)은 접근법이다.")
        good,bad,invalid=attempt(docs,ch,u,next(iter(ch.lookup)))
        self.assertFalse(bad or invalid)
        self.assertEqual("explicit_bound",good[u["id"]]["relation_proofs"][0]["mode"])

    def test_prediction_not_observed_result(self):
        docs,idx,ch=make("The capacity estimate is a predicted result, not an observed result. Actual laboratory measurements are a separate study.")
        u=unit("용량 추정치(capacity estimate)는 실제 관측 결과다.")
        good,bad,invalid=attempt(docs,ch,u,next(iter(ch.lookup)))
        self.assertFalse(good or invalid);self.assertEqual("claim_relation_contradiction",bad[u["id"]]["code"])
        u=unit("용량 추정치(capacity estimate)는 관측 결과가 아니라 예측 결과다.")
        good,bad,invalid=attempt(docs,ch,u,next(iter(ch.lookup)))
        self.assertFalse(bad or invalid);self.assertEqual(2,len(good[u["id"]]["relation_proofs"]))

    def test_korean_relation_and_multiple_subjects(self):
        text="에코 모델은 관측 결과가 아니라 예측 결과다. 관측된 실험 결과와 비교하는 과정이 뒤따른다."
        docs,idx,ch=make(text)
        u=unit("에코 모델은 관측 결과다.")
        good,bad,invalid=attempt(docs,ch,u,next(iter(ch.lookup)))
        self.assertFalse(good or invalid);self.assertEqual("claim_relation_contradiction",bad[u["id"]]["code"])
        self.assertEqual([("method","negated")],[(r["role"],r["polarity"]) for r in extract_sentence("알파는 방법이 아니라 베타는 목표다.")])

    def test_no_false_match_role_modifier_or_different_subject(self):
        self.assertFalse(extract_sentence("Beta is a target species, not a method."))
        self.assertEqual([("method","affirmed")],[(r["role"],r["polarity"]) for r in extract_sentence("Beta is a method to reach the target.")])
        self.assertFalse(extract_sentence("It is important to develop a method and define the target."))
        docs,idx,ch=make("Beta is a concept. Research on restoration provides a broad explanation of applications and limits.")
        u=unit("알파(Alpha)는 구현 방법이다.")
        good,bad,invalid=attempt(docs,ch,u,next(iter(ch.lookup)))
        self.assertFalse(bad or invalid)
        self.assertEqual("semantic_only",good[u["id"]]["relation_proofs"][0]["mode"])

    def test_attribution_distinction_stays_with_semantic_review(self):
        docs,idx,ch=make("Alpha is a goal, not a method. Other papers compare definitions and application concepts.")
        u=unit("알파(Alpha)는 일부 연구에서 구현 방법이다.")
        good,bad,invalid=attempt(docs,ch,u,next(iter(ch.lookup)))
        self.assertFalse(bad or invalid)
        self.assertEqual("semantic_only",good[u["id"]]["relation_proofs"][0]["mode"])

    def test_conflicting_other_source_does_not_override_selected_support(self):
        docs=docs_for("Alpha is a goal, not a method. This source explains an objective rather than a technique.",
                      "Alpha is a method for implementation. This second source describes practical use.")
        idx=PassageIndex(docs);p,_=idx.packet();ch=PassageChoices(idx,p)
        u=unit("알파(Alpha)는 구현 방법이다.",["source_1","source_2"])
        selected=next(a for a,(k,_) in ch.lookup.items() if k=="source_2")
        good,bad,invalid=attempt(docs,ch,u,selected)
        self.assertFalse(bad or invalid)
        self.assertEqual("source_2",good[u["id"]]["relation_proofs"][0]["source"]["source_key"])
        selected=next(a for a,(k,_) in ch.lookup.items() if k=="source_1")
        good,bad,invalid=attempt(docs,ch,u,selected)
        self.assertFalse(good or invalid);self.assertEqual("claim_relation_contradiction",bad[u["id"]]["code"])

    def test_explicit_original_sentence_included_in_compact_final_packet(self):
        text=("A broad background discussion about related concepts and methods in a variety of settings. "*6)+STAGE+(" Further general material unrelated to the exact definition. "*5)
        docs,idx,ch=make(text)
        u=unit("스테이지 0(Stage 0)는 시공 기법이다.")
        prior={u["id"]:{"kind":"fact","anchors":[{"source_key":"source_1","passage_id":idx.by_source["source_1"][0].id}]}}
        ids=relation_passage_ids(idx,[u])
        self.assertTrue(ids["source_1"])
        packet=audit_packet(idx,[u],prior,False)
        self.assertTrue(set(ids["source_1"])<={pid for pid,_ in packet["source_1"]["passages"]})
        c=PassageChoices(idx,packet)
        self.assertTrue(relation_payload(c,[u]))
        self.assertTrue(writer_relation_cards(c))

    def test_manifest_relation_proof_tampering_blocked(self):
        docs,idx,ch=make(STAGE+" The study discusses different implementation approaches.")
        u=unit("스테이지 0(Stage 0)는 복원 목표 상태다.")
        good,bad,invalid=attempt(docs,ch,u,next(iter(ch.lookup)))
        self.assertFalse(bad or invalid)
        from report_pipeline.relation_proof import verify_relation_proofs
        proof=good[u["id"]]["relation_proofs"]
        anchors={a["passage_id"]:a for a in good[u["id"]]["audit"]["anchors"]}
        self.assertTrue(verify_relation_proofs(u,proof,anchors))
        for k in ("role","polarity","relation_id","subject_match_sha256","cue_start"):
            tamper=copy.deepcopy(proof);tamper[0]["source"][k]="forged"
            with self.assertRaises(EvidenceError):verify_relation_proofs(u,tamper,anchors)
        with self.assertRaises(EvidenceError):verify_relation_proofs(u,[],anchors)

if __name__=="__main__":unittest.main()
