"""Incident regressions using short public-original facts and synthetic context.
No paid calls; deliberately incorrect mocked passes exercise code-side guards."""
import copy,sys,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
from report_pipeline.event_cards import ReportPassageIndex as PassageIndex
from report_pipeline.passage_index import PassageChoices,UnsupportedEvidenceError
from report_pipeline.measurement_cards import candidates,seed_explicit_measurements,bind_inventory,approved_rows,decode_measurements,revalidate_measurements
from report_pipeline.quantity_match import quantities,missing_quantities,quantity_occurrences
from report_pipeline.final_quality import decode_quality,quality_schema,audit_packet
from report_pipeline.claim_context import enforce_comparison_context,comparison_design_passages
from report_pipeline.local_repair import repair_slots
from report_pipeline.reader_context import comparison_payload
from test_final_quality import fake_quality_row

# Official SFWMD source: exact short event clause; surrounding context is
# synthetic to test boundaries and the separate, later related construction.
EVENT="construction for the Kissimmee River Restoration Project began in 1999 with backfilling 8 miles of the C-38 canal"
URL="https://www.sfwmd.gov/our-work/kissimmee-river"
def doc(text,title="Kissimmee River",url=URL):
    return {"title":title,"url":url,"publisher":"Fixture","kind":"html","document_text":text}

def setup(*docs):
    idx=PassageIndex(list(docs));return idx,PassageChoices(idx,idx.packet()[0])

def unit(text,group="section.03-1.0",keys=None,context=""):
    return {"id":group+".0","group":group,"text":text,"context":context,"source_keys":keys or ["source_1"]}

class EventComparisonTests(unittest.TestCase):
    def test_explicit_date_event_card_when_model_omits_it(self):
        d=doc("Initial plans were considered. "+EVENT+". Other project works used levee removal later in the program.")
        idx,ch=setup(d);units=[unit("키시미 강 복원 공사는 1999년 C-38 운하 일부를 되메우는 작업으로 시작했다.")]
        rows=candidates(ch,units);self.assertTrue(rows)
        approved,errors=decode_measurements([],ch,rows);self.assertFalse(approved or errors)
        approved,routes=seed_explicit_measurements(ch,rows,approved)
        self.assertTrue(routes);self.assertEqual("construction_start",routes[0]["role"])
        c=next(x for x in approved.values() if x["value"]=="1999")
        self.assertIn("backfilling",c["metric_original"])
        self.assertEqual("date_or_duration",c["result_status"])
        self.assertEqual(approved,revalidate_measurements(idx,approved))
        bind_inventory(idx,approved);available=list(approved_rows(ch,units).values())
        alias=available[0]["passage_aliases"][0]
        positive=quality_schema(ch,units)["properties"]["units"]["properties"][units[0]["id"]]
        self.assertIn("anyOf",positive)
        for text,expected in [
            ("키시미 강 복원 공사는 1999년 C-38 운하 일부를 되메우는 작업으로 시작했다.","pass"),
            ("키시미 강 복원 공사는 1999년 제방 철거를 시작으로 착공했다.","claim_event_method_conflict"),
            ("키시미 강 복원 사업의 공사는 1999년 완료됐다.","claim_event_phase_conflict"),
            ("키시미 강 복원 공사는 1999년 시작했고 이후 관련 제방 철거가 진행되었다.","pass")]:
            u=unit(text)
            # This mocked pass verifies the code's explicit-conflict guard;
            # the last claim still needs independent evidence in production.
            row=fake_quality_row(u,alias,measurement_rows=available)
            a,b,f=decode_quality({"units":{u["id"]:row}},ch,[u],[d],{u["id"]:{"kind":"fact"}})
            self.assertFalse(f,(text,f))
            if expected=="pass":self.assertTrue(a,(text,b))
            else:self.assertEqual(expected,b[u["id"]]["code"])

    def test_event_clipped_windows_get_exact_additional_anchor(self):
        # Event longer than default overlap; place it across window boundary.
        from report_pipeline.passage_index import _windows
        found=False
        for n in range(12,43):
            text=("context "*n)+", "+EVENT+". Later associated works were undertaken. "*6
            lo=text.index(EVENT);hi=lo+len(EVENT)
            if any(x<=lo and hi<=y for x,y in _windows(text)):continue
            found=True;idx,ch=setup(doc(text))
            self.assertTrue(any(p.start<=lo and hi<=p.end for p in idx.by_source["source_1"]))
            rows=candidates(ch,[unit("1999년에 공사에 착수했다.")])
            cards,routes=seed_explicit_measurements(ch,rows)
            self.assertTrue(cards);self.assertTrue(routes)
            self.assertTrue(all(idx.resolve(c["source_key"],c["passage_id"]) for c in cards.values()))
            break
        self.assertTrue(found,"fixture must exercise a clipped original")

    def test_no_event_autoroute_for_prediction_or_wrong_phase(self):
        for text in [
           "The construction for the project was planned to begin in 2025 with industrial equipment.",
           "The construction for the project might have begun in 1999, although no official record is available.",
           "Construction for the project did not begin in 1999, despite proposals for that year.",
           "A report published in 1999 discussed the future project design. Work remained under planning."]:
            idx,ch=setup(doc(text))
            cards,routes=seed_explicit_measurements(ch,candidates(ch))
            self.assertFalse(cards or routes,text)

    def test_mile_exact_normalization_and_reject_different_length(self):
        self.assertEqual({("mile","44")},quantities("44마일"))
        self.assertEqual({("mile","44")},quantities("44 miles"))
        self.assertEqual({("mile2","44")},quantities("44 square miles"))
        self.assertEqual({("mile2","44")},quantities("44제곱마일"))
        self.assertTrue(missing_quantities("44마일",["44 square miles"]))
        self.assertTrue(missing_quantities("44마일",["44 kilometers"]))
        self.assertFalse(missing_quantities("44마일",["44 miles"]))
        self.assertFalse(quantities("44 million people in the region") & {("mile","44")})
        idx,ch=setup(doc("The report describes a total of 44 miles of the historic river channel. Additional maps identify its project boundary."))
        u=unit("역사적 하천 구간 44마일을 복원 대상으로 삼았다.")
        rows=candidates(ch,[u]);approved,routes=seed_explicit_measurements(ch,rows)
        self.assertEqual("literal_length",routes[0]["role"])
        self.assertEqual("unclear",next(iter(approved.values()))["result_status"])
        bind_inventory(idx,approved)
        self.assertTrue(approved_rows(ch,[u]))

    def test_comparison_title_word_cannot_exempt_same_site_claim(self):
        # Short original study cue plus synthetic surrounding context;
        # selected model anchor specifically omits this design.
        source=("After two years following restoration, observations described increased vegetation diversity. "+
                "Background measurements and summary descriptions were collected. "*8+
                "Comparisons with a reach restored six years earlier suggested a different trajectory. "+
                "The results in the study showed vegetation differences across locations. "*9)
        d=doc(source,"Whychus Creek","https://www.mdpi.com/2073-445X/15/3/500")
        idx,ch=setup(d)
        # Put design and shorter duration within the relevant bounded context.
        selected=next(p for p in idx.by_source["source_1"] if "increased vegetation diversity" in p.text and "Comparisons" not in p.text)
        wrong=unit("식생 다양성 | 개선 | 더 성숙","table.table_1.0",context="한 구간의 복원 전후 비교 | 측정 항목 | 복원 후 (2년) | 복원 후 (6년)")
        self.assertTrue(comparison_design_passages(idx,wrong,{"source_1"}))
        with self.assertRaisesRegex(UnsupportedEvidenceError,"서로 다른 조사 구간"):
            enforce_comparison_context(wrong,[selected],idx)
        prior={wrong["id"]:{"kind":"fact","anchors":[{"source_key":"source_1","passage_id":selected.id}]}}
        pck=audit_packet(idx,[wrong],prior)
        shown=PassageChoices(idx,pck);refs=comparison_payload(shown,[wrong])[wrong["id"]]["source_1"]
        self.assertTrue(any("Comparisons with a reach" in shown.resolve(a).text for a in refs))
        alias=next(a for a,(k,pid) in ch.lookup.items() if pid==selected.id)
        row=fake_quality_row(wrong,alias)
        row["bindings"]["report_time_or_comparison"]="c0"
        good,bad,invalid=decode_quality({"units":{wrong["id"]:row}},ch,[wrong],[d],prior)
        self.assertFalse(good or invalid);self.assertEqual("claim_comparator_header_conflict",bad[wrong["id"]]["code"])
        correct=unit(wrong["text"],"table.table_1.0",context="서로 다른 복원 구간 비교 | 측정 항목 | 캐니언 리치 4 (복원 경과 2년) | 캠프 폴크 메도 (복원 경과 6년)")
        enforce_comparison_context(correct,[selected],idx)
        generic=unit(wrong["text"],"table.table_1.0",context="다른 구간 비교 | 측정 항목 | 2년 경과 구간 | 6년 경과 구간")
        enforce_comparison_context(generic,[selected],idx)

    def test_no_cross_source_comparison_veto_and_no_blanket_longitudinal_block(self):
        a=doc("We followed the same site and monitored the population for two years and six years. Counts were collected annually for the same study.","Actual follow-up","https://example.org/a")
        b=doc("At two years after restoration the measurements showed change. Comparisons with a reach restored six years earlier reflected other sites.","Distinct sites","https://example.org/b")
        idx,ch=setup(a,b)
        u=unit("개체수 | 증가 | 유지","table.table_1.0",keys=["source_1","source_2"],context="동일 구간의 변화 | 측정 | 복원 후 (2년) | 복원 후 (6년)")
        enforce_comparison_context(u,[idx.by_source["source_1"][0]],idx)
        with self.assertRaises(UnsupportedEvidenceError):enforce_comparison_context(u,[idx.by_source["source_2"][0]],idx)

    def test_actual_problem_title_and_headers_targeted(self):
        report={"sources":[{}],"tables":[{"id":"table_1","title":"한 구간의 변화","headers":["측정","복원 후 (2년)","복원 후 (6년)"],"rows":[["식생","증가","증가"]]}]}
        e=UnsupportedEvidenceError("different sites",code="claim_comparator_header_conflict",field="table.table_1.0.0")
        self.assertEqual({"table.table_1.0","table.table_1.header.1","table.table_1.header.2","table.table_1.title"},set(repair_slots(report,e)))
