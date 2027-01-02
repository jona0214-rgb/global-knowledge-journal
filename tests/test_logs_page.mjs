import assert from "node:assert/strict";
import fs from "node:fs/promises";
import vm from "node:vm";


class FakeClassList {
  remove() {}
}


class FakeElement {
  constructor() {
    this.innerHTML = "";
    this.classList = new FakeClassList();
  }
}


const historyElement = new FakeElement();
const history = [
  {
    date: "2026-10-04",
    title: "자동화 공개 테스트",
    scheduled_for_kst: "2026-10-04T00:00:00+09:00",
    workflow_started_at: "2026-10-03T15:04:00Z",
    catalog_updated_at: "2026-10-03T15:08:00Z",
    publication_target_kst: "2026-10-04T07:00:00+09:00",
    publication_pushed_at: "2026-10-03T22:00:20Z",
    scheduler_delay_seconds: 240,
    setup_duration_seconds: 60,
    generation_duration_seconds: 180,
    run_url: "https://github.com/example/actions/runs/1",
    publication_run_url: "https://github.com/example/actions/runs/2",
    api_usage: {
      totals: { total_tokens: 120000, input_tokens: 110000, output_tokens: 10000,
        requests: 15, web_search_calls: 3, complete_response_usage: true,
        cached_input_tokens: 1000, reasoning_output_tokens: 0, failed_requests: 0 },
      new_verification_stages: { total_tokens: 40000 },
      source_recovery: {restored_candidates:11,revalidated:6,reused:6,changed:0,unavailable:0,hosted_search_rounds:0},
      comparison: { legacy_logged_mean: {delta_tokens: 32496.8, delta_pct: 37.1},
        legacy_20261228_comparable: {delta_tokens: 1000, delta_pct: 1},
        source_assessment_input_reference: {actual_input_tokens: 18000,reference_tokens: 39493,delta_pct: -54.4,target_reduction_pct:50},
        writer_recovery_reference: { stages: {writing: {actual_input_per_response:42000,target_input_per_response:45000,delta_pct:-54.4}}} },
      stages: {claim_review: { input_tokens: 35000, output_tokens: 5000, total_tokens: 40000, requests: 7 }},
    },
  },
];
const source = await fs.readFile(
  new URL("../logs.js", import.meta.url),
  "utf8",
);

const context = vm.createContext({
  console,
  Intl,
  Date,
  document: {
    getElementById(id) {
      assert.equal(id, "generation-history");
      return historyElement;
    },
  },
  fetch: async () => ({
    ok: true,
    json: async () => history,
  }),
});

vm.runInContext(source, context, { filename: "logs.js" });
await new Promise((resolve) => setTimeout(resolve, 0));

assert.match(historyElement.innerHTML, /생성 예약/);
assert.match(historyElement.innerHTML, /스테이징 저장/);
assert.match(historyElement.innerHTML, /공개 목표/);
assert.match(historyElement.innerHTML, /main 승격/);
assert.match(historyElement.innerHTML, /생성 Actions 로그/);
assert.match(historyElement.innerHTML, /공개 Actions 로그/);
assert.match(historyElement.innerHTML, /공개 승격 완료/);

assert.match(historyElement.innerHTML, /120,000/);
assert.match(historyElement.innerHTML, /40,000/);
assert.match(historyElement.innerHTML, /기존 기록 평균 대비/);
assert.match(historyElement.innerHTML, /\+37.1%/);
assert.match(historyElement.innerHTML, /개별 주장 검증/);
assert.match(historyElement.innerHTML, /원문 적합성 평가 입력/);
assert.match(historyElement.innerHTML, /39,493/);
assert.match(historyElement.innerHTML, /-54.4%/);
assert.match(historyElement.innerHTML, /실제 청구액 비교가 아닙니다/);
assert.match(historyElement.innerHTML, /리포트 작성 1회 평균 입력/);
assert.match(historyElement.innerHTML, /42,000/);
assert.match(historyElement.innerHTML, /45,000/);
assert.match(historyElement.innerHTML, /이전 후보 11개/);
assert.match(historyElement.innerHTML, /재사용 6개/);
assert.match(historyElement.innerHTML, /추가 검색 0회/);
console.log("logs_page_test=ok");

// Actual metadata seed: no fabricated fixture values for the December 31 incident.
const operations = JSON.parse(await fs.readFile(new URL("../public/operation-history.json", import.meta.url), "utf8"));
const failure = operations.find(x => x.run_id === "52913527291");
assert.ok(failure);
context.renderGenerationHistory(history, operations);
assert.match(historyElement.innerHTML, /생성 실패/);
assert.match(historyElement.innerHTML, /수치·비율이 연결 원문에서 확인되지 않음/);
assert.match(historyElement.innerHTML, /342,624/);
assert.match(historyElement.innerHTML, /term\.2\.1/);
assert.match(historyElement.innerHTML, /PASS_WITH_WARNINGS/);
assert.match(historyElement.innerHTML, /공개 실패/);
assert.match(historyElement.innerHTML, /중단 결정 시각/);
assert.match(historyElement.innerHTML, /오류 기록 시각\(중단 결정 시각 미확인\)/);
assert.ok(historyElement.innerHTML.indexOf("342,624") < historyElement.innerHTML.indexOf("120,000"));
const unsafe = { ...failure, run_url: 'javascript:alert(1)', topic: '<script>test</script>' };
context.renderGenerationHistory([], [unsafe, unsafe]);
assert.doesNotMatch(historyElement.innerHTML, /href="javascript:/);
assert.doesNotMatch(historyElement.innerHTML, /<script>/);
assert.equal((historyElement.innerHTML.match(/timeline-card-failed/g) || []).length, 1);
console.log("operation_timeline_test=ok");
context.renderGenerationHistory([], [{...failure, error_review_artifact:{id:"8888",expires_at:"2099-01-01T00:00:00Z"},details_artifact:{id:"7777",expires_at:"2099-01-01T00:00:00Z"},
  source_quality:{result:"PASS_WITH_WARNINGS",strict_result:"PASS",warning_codes:["source_language_group_missing"],language_diversity:{korean:3,foreign:0,unknown:0}}}]);
assert.match(historyElement.innerHTML,/오류 리포트 검토본\(HTML ZIP\)/);
assert.match(historyElement.innerHTML,/actions\/runs\/52913527291#artifacts/);
assert.match(historyElement.innerHTML,/journal-error-review-52913527291-1/);
assert.doesNotMatch(historyElement.innerHTML,/\/artifacts\/8888/);
assert.match(historyElement.innerHTML,/실패 상세 기록\(JSON\)/);
assert.match(historyElement.innerHTML,/외국어 0개/);
assert.match(historyElement.innerHTML,/출처 품질:<\/strong> PASS · 기존 기준 PASS/);
assert.doesNotMatch(historyElement.innerHTML,/원문 언어 다양성 부족/);

// Published generation card still exposes reviewer after operation deduplication.
context.renderGenerationHistory([{...history[0],run_id:"1234",run_attempt:"1"}],
  [{run_id:"1234",run_attempt:"1",kind:"generation",status:"staged",human_review_artifact:{id:"5555",expires_at:"2099-01-01T00:00:00Z"}}]);
assert.match(historyElement.innerHTML,/휴먼 리뷰 파일\(HTML ZIP\)/);
assert.match(historyElement.innerHTML,/actions\/runs\/1234#artifacts/);
assert.match(historyElement.innerHTML,/journal-human-review-1234-1/);
assert.doesNotMatch(historyElement.innerHTML,/\/artifacts\/5555/);
assert.equal((historyElement.innerHTML.match(/class="timeline-card"/g)||[]).length,1);

// Missing and expired artifacts never produce download links. Invalid IDs cannot
// inject an arbitrary URL into the public Logs page.
assert.equal(context.artifactLink({run_id:"1234",run_attempt:"1"},null,"review","journal-human-review"),"");
assert.match(context.artifactLink({run_id:"1234",run_attempt:"1"},{id:"5555",expires_at:"2000-01-01T00:00:00Z"},"review","journal-human-review"),/보존 기간 만료/);
assert.doesNotMatch(context.artifactLink({run_id:"1234",run_attempt:"1"},{id:"5555",expires_at:"2000-01-01T00:00:00Z"},"review","journal-human-review"),/href=/);
assert.equal(context.artifactLink({run_id:"1234/evil",run_attempt:"1"},{id:"5555"},"review","journal-human-review"),"");
console.log("artifact_access_test=ok");
