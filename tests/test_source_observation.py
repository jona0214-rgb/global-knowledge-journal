"""Observation never fabricates missing sources or converts factual failure to pass."""
import copy,json,tempfile,unittest,hashlib
from pathlib import Path
from unittest.mock import Mock,patch
import test_passage_index as f
import test_source_discovery_recovery as d
import generate_report as gen
import run_daily_report as daily
from report_pipeline import source_observation as obs
from report_pipeline.source_documents import validate_review_anchors,public_evidence
from report_pipeline.source_evidence import validate_source_bindings,EvidenceError
from report_pipeline.passage_index import PassageIndex,resolve_whole_verdict
from report_pipeline.source_usage import require_draft_coverage
from report_pipeline.claim_evidence import collect_units,validate_claim_batch,citation_groups
from report_pipeline.final_quality import quality_manifest,required_checks,required_bindings,CHECKS,BINDINGS,risk_units
from report_pipeline.publication_gate import verify_bundle,file_sha256,METHOD_FINAL_QUALITY
from report_pipeline.document_identity import make_record

class ObservationTests(unittest.TestCase):
    def setUp(self):
        self.token=obs.ACTIVE.set(obs.Observation())
    def tearDown(self):
        obs.ACTIVE.reset(self.token)
    def codes(self):
        return {w["code"] for w in obs.active().warnings}
    def report(self,n):
        docs=copy.deepcopy(f.DOCS[:n])
        for x in docs:
            x.update(kind="editorial_report",case_evidence={"role":"context","name":"","origin":""})
        r=f.report_for();r["sources"]=r["sources"][:n]
        for s in r["sections"]:s["source_keys"]=["source_1"]
        r["source_quality"]=obs.active().snapshot()
        return r,docs
    def test_partial_collection_one_to_five_no_case(self):
        for n in range(1,6):
            with self.subTest(n=n):
                client=Mock();client.responses.create.side_effect=[d.candidate_response(0,n),d.candidate_response(n,0)]
                with patch.object(gen,"official_candidates",return_value=[]),patch.object(gen,"discover_external_candidates",return_value=[]),patch.object(gen,"retrieve_candidates",side_effect=lambda candidates,**kwargs:[d.document(c) for c in candidates]),patch.object(gen,"assess_source_documents",side_effect=lambda c,t,docs,**kw:docs),patch.object(gen,"reassess_qualified_cases",return_value=[]):
                    selected=gen.research_report_sources(client,"2026-12-31","test")
                self.assertEqual(n,len(selected))
                self.assertTrue({"source_count_below_six","direct_case_missing"}<=self.codes())
    def test_zero_source_never_passes(self):
        client=Mock();client.responses.create.return_value=d.candidate_response(0,0)
        with patch.object(gen,"official_candidates",return_value=[]),patch.object(gen,"discover_external_candidates",return_value=[]):
            with self.assertRaises(EvidenceError):gen.research_report_sources(client,"2026-12-31","test")
        self.assertIn("source_gate_zero_qualified",self.codes())
    def test_dynamic_wire_schema_and_bindings(self):
        canonical=gen.load_json(gen.REPORT_SCHEMA_PATH)["schema"]
        for n in range(1,6):
            r,docs=self.report(n);keys=gen.API_SOURCE_KEYS[:n]
            schema=gen.build_api_response_schema(canonical,keys)
            self.assertEqual(list(keys),schema["properties"]["sources"]["required"])
            self.assertEqual(list(keys),schema["properties"]["quotation"]["properties"]["source_key"]["enum"])
            self.assertEqual(min(n,3),schema["properties"]["reading_plan"]["minItems"])
            validate_source_bindings(r,docs)
            bad=copy.deepcopy(r);bad["sources"][0]["url"]="https://invalid.example"
            with self.assertRaises(EvidenceError):validate_source_bindings(bad,docs)
            with self.assertRaises(ValueError):gen.normalize_api_report({"sources":dict(zip(keys,r["sources"]))|{"source_6":{}}},keys)
    def test_partial_plan_preserves_only_resolved_originals(self):
        r,docs=self.report(2);idx=PassageIndex(docs)
        pid=idx.by_source["source_1"][0].id
        kept={"01":{"focus":"Supported original","anchors":[{"source_key":"source_1","passage_id":pid}]}}
        plan=gen.observed_plan(kept,idx,{"04":"plan_no_direct_case"},{},{},{},{pid})
        self.assertEqual(kept,plan["fields"])
        self.assertTrue({"plan_coverage_below_target","plan_required_field_missing","plan_source_coverage"}<=self.codes())
        kept["01"]["anchors"][0]["passage_id"]="fabricated"
        with self.assertRaises(EvidenceError):gen.observed_plan(kept,idx,{},{},{},{},{pid})
    def test_context_case_and_unused_original_review_no_waiver_of_facts(self):
        r,docs=self.report(4);idx=PassageIndex(docs)
        require_draft_coverage(r,idx)
        full=f.whole_for(idx,r);resolved=resolve_whole_verdict(r,idx,full,set(idx.by_id))
        validate_review_anchors(r,docs,resolved)
        self.assertFalse(docs[1]["review_anchors"])
        bad=copy.deepcopy(full);bad["passed"]=False;bad["issues"]=[{"field":"section.04.0","code":"wrong_number","detail":"wrong metric"}]
        with self.assertRaises(EvidenceError):resolve_whole_verdict(r,idx,bad,set(idx.by_id))
        unit={"id":"u","group":"section.04.0","text":"이동량은 15% 증가했다.","source_keys":["source_1"],"context":""}
        with self.assertRaises(EvidenceError):validate_claim_batch([unit],docs,{"claims":[{"id":"u","kind":"fact","supported":True,"issue":"","anchors":[{"source_key":"source_1","assertion":unit["text"],"passage":f.ORIGINAL}]}]})
    def test_gate_rejects_missing_audit_notice_tampering_or_invented_source(self):
        # Small synthetic fixture through the real current gate; independent
        # adjudication is simulated with exact matching original passages.
        r,docs=self.report(1)
        doc=docs[0]
        doc.update(title="자료 설명",document_text="The document describes the scope and limitations of the underlying topic, rather than a particular real-world implementation.")
        doc.update(document_sha256=hashlib.sha256(doc["document_text"].encode()).hexdigest(),retrieved_at="2026-12-31T00:00:00Z",doi_check={"status":"no_doi_found"},publisher_identity=make_record(doc["publisher"],"publisher","explicit_publisher"),source_origins=[])
        r={"title":"자료 설명","sections":[{"id":"04","title":"적용 범위","source_keys":["source_1"],"body":["자료에는 적용 범위와 제약이 설명되어 있다."]}],"quotation":{"kind":"paraphrase","quote":"The document describes scope and limitations.","source_url":doc["url"],"source_title":doc["title"]},"sources":[{k:doc[k] for k in ("url","title","publisher")}]}
        obs.warn("source_count_below_six","collection");obs.warn("direct_case_missing","collection",field="04")
        idx=PassageIndex(docs);p=idx.by_source["source_1"][0]
        whole=f.whole_for(idx,r)
        validate_review_anchors(r,docs,resolve_whole_verdict(r,idx,whole,set(idx.by_id)))
        obs.metrics("final_usage",selected=1,used=1,case_ready=False)
        r["source_quality"]=obs.active().snapshot()
        units=collect_units(r);audit=[]
        for u in units:
            row=validate_claim_batch([u],docs,{"claims":[{"id":u["id"],"kind":"fact","supported":True,"issue":"","anchors":[{"source_key":"source_1","assertion":u["text"],"passage":p.text,"passage_id":p.id,"start":p.start,"end":p.end}]}]})[0]
            row["verdict"]="supported";audit.append(row)
        r["claim_citations"]=citation_groups(units,audit)
        records={}
        for u in risk_units(r,audit):
            self.assertFalse(required_bindings(u))
            records[u["id"]]={"checks":{k:"match" if k in required_checks(u) else "not_applicable" for k in CHECKS},"binding_hashes":dict.fromkeys(BINDINGS),"binding_proofs":dict.fromkeys(BINDINGS),"quantity_proofs":[],"relation_proofs":[],"status_proofs":[],"audit":next(a for a in audit if a["id"]==u["id"])}
        quality=quality_manifest(r,audit,records)
        manifest={"method":METHOD_FINAL_QUALITY,"review":"passed","source_quality":r["source_quality"],"case_evidence_version":3,"source_identity_version":1,"identity_evidence_version":1,"passage_index_version":1,"claim_verdict_version":2,"claims":audit,"final_quality_audit":quality,"sources":public_evidence(docs)}
        with tempfile.TemporaryDirectory() as temp:
            prefix=Path(temp)/"test";files=[Path(str(prefix)+"_Report."+ext) for ext in ("json","html","pdf")]
            html=obs.NOTICE+obs.CASE_NOTICE+'<a href="#source-1">[1]</a><div id="source-1"></div>'
            files[2].write_bytes(b"PDF fixture")
            def write():
                files[0].write_text(json.dumps(r));files[1].write_text(html)
                manifest["artifact_sha256"]={p.name:file_sha256(p) for p in files}
                Path(str(prefix)+"_Evidence.json").write_text(json.dumps(manifest))
            def verify():verify_bundle(prefix,require_case_policy=True,require_identity_policy=True,require_specific_case=True,require_work_policy=True)
            write();verify()
            files[2].write_bytes(b"modified")
            with self.assertRaisesRegex(EvidenceError,"hash mismatch"):verify()
            write();manifest["final_quality_audit"]=None;write()
            with self.assertRaises(EvidenceError):verify()
            manifest["final_quality_audit"]=quality;html=html.replace(obs.NOTICE,"");write()
            with self.assertRaisesRegex(EvidenceError,"warning"):verify()
            html=obs.NOTICE+html;manifest["source_quality"]={**manifest["source_quality"],"warnings":[]};write()
            with self.assertRaises(EvidenceError):verify()
    def test_non_source_budget_exception_stays_hard(self):
        from report_pipeline.review_budget import BudgetExceeded
        with patch.object(daily,"_run_api_impl",side_effect=BudgetExceeded("estimated_token_limit","writing")),patch.dict("os.environ",{"REPORT_SOURCE_QUALITY_MODE":"observe"}):
            with self.assertRaises(BudgetExceeded):daily.run_api()

    def test_kpi_deduplicates_attempts_and_publications(self):
        from summarize_source_observation import summarize
        q={"mode":obs.MODE,"result":"PASS_WITH_WARNINGS","metrics":{"collection":{"eligible":4},"final_usage":{"case_ready":False}},"warnings":[{"stage":"collection","code":"direct_case_missing","action":"continue"}]}
        row={"kind":"generation","run_id":"42","run_attempt":"1","selected_date":"2027-01-01","category":"history","status":"staged","source_quality":q}
        failed={**row,"run_id":"43","status":"failed","failure_stage":"review","reason_code":"numeric_mismatch"}
        report={"date":"2027-01-01","source_quality":q}
        catalog=[{"date":"2027-01-01","status":"published_api","main_category":"history"}]
        result=summarize([report,report],catalog,[row,row,failed],"2027-01-01","2027-01-02")
        self.assertEqual(1,result["observation_publications"])
        self.assertEqual(2,result["unique_attempt_logs"])
        self.assertEqual(1,result["attempt_outcomes"]["failed"])
        self.assertEqual(["2027-01-02"],result["missing_dates"])
        self.assertEqual(8,result["source_funnel_attempt_totals"]["eligible"])

    def test_case_omission_is_exact_source_free_nonclaim(self):
        r,docs=self.report(1)
        sec=next(s for s in r["sections"] if s["id"]=="04")
        sec["body"]=["Invented case in 2007.", "Unsupported legislative result."]
        obs.warn("direct_case_missing","collection")
        obs.omit_case(r)
        self.assertTrue(obs.case_omitted(r))
        self.assertNotIn("2007",json.dumps(r,ensure_ascii=False))
        self.assertTrue(all(u.get("editorial_label") and not u["source_keys"] for u in collect_units(r) if u["group"] in {"heading.04","section.04.0"}))
        require_draft_coverage(r,PassageIndex(docs))
        original=f.whole_for(PassageIndex(docs),r)
        idx=PassageIndex(docs)
        validate_review_anchors(r,docs,resolve_whole_verdict(r,idx,original,set(idx.by_id)))
        r["sections"][0]["body"].append("실제 수치는 90% 증가했다.")
        self.assertFalse(obs.case_omitted(r))
        with self.assertRaises(EvidenceError):require_draft_coverage(r,idx)
