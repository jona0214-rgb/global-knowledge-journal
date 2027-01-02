const generationHistoryEl = document.getElementById("generation-history");

function escapeHtml(value) {
  return String(value ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#039;");
}

function formatKstTimestamp(value) {
  const date = new Date(String(value || ""));
  if (Number.isNaN(date.getTime())) {
    return "-";
  }
  return new Intl.DateTimeFormat("ko-KR", {
    timeZone: "Asia/Seoul",
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
    hour12: false,
  }).format(date);
}

function formatDuration(totalSeconds) {
  if (totalSeconds === null || totalSeconds === undefined || totalSeconds === "") return "-";
  const seconds = Number(totalSeconds);
  if (!Number.isFinite(seconds) || seconds < 0) {
    return "-";
  }
  const minutes = Math.floor(seconds / 60);
  const remainder = Math.round(seconds % 60);
  return minutes > 0 ? `${minutes}분 ${remainder}초` : `${remainder}초`;
}

function actionLink(url, label) {
  return typeof url === "string" && /^https:\/\/github\.com\/[A-Za-z0-9_.-]+(?:\/[A-Za-z0-9_.-]+)*\/actions\/runs\/\d+$/.test(url)
    ? `<a href="${escapeHtml(url)}" target="_blank" rel="noopener">${escapeHtml(label)}</a>`
    : "";
}

function formatTokens(value) {
  return typeof value === "number" && Number.isFinite(value)
    ? new Intl.NumberFormat("ko-KR", { maximumFractionDigits: 1 }).format(value)
    : "-";
}
function formatDelta(value) {
  return typeof value === "number" && Number.isFinite(value) ? (value > 0 ? "+" : "") + formatTokens(value) : "-";
}
function renderApiUsage(usage) {
  if (!usage || !usage.totals || typeof usage.totals.total_tokens !== "number") {
    return '<p class="timeline-description">API 사용량: 미집계(기존 기록)</p>';
  }
  const total = usage.totals;
  const comparison = usage.comparison || {};
  const legacy = comparison.legacy_logged_mean;
  const comparable = comparison.legacy_20261228_comparable;
  const extra = usage.new_verification_stages || {};
  const assessment = comparison.source_assessment_input_reference;
  const recovery = comparison.writer_recovery_reference;
  const sourceRecovery = usage.source_recovery;
  const stageLabels = {
    research: "출처 검색", source_assessment: "원문 적합성 검증", evidence_plan: "작성 근거 계획", writing: "리포트 작성",
    repair: "문단 보완", whole_review: "전체 리포트 검토", claim_review: "개별 주장 검증",
    topic_selection: "주제 후보 보충", case_reassessment: "직접 사례 판정", claim_repair: "주장 보완", quotation_repair: "인용 보완", final_quality_review: "최종 품질 검증", other: "기타"
  };
  const rows = Object.entries(usage.stages || {}).map(([key, stage]) =>
    `<li>${escapeHtml(stageLabels[key] || key)}: 입력 ${escapeHtml(formatTokens(stage.input_tokens))} / 출력 ${escapeHtml(formatTokens(stage.output_tokens))} / 합계 ${escapeHtml(formatTokens(stage.total_tokens))} 토큰, ${escapeHtml(formatTokens(stage.requests))}회</li>`
  ).join("");
  const completeness = total.complete_response_usage ? "수신한 응답의 토큰 집계 완료" : "일부 요청 사용량 미확인(하한)";
  return `
    <div class="timeline-usage">
      <dl class="timeline-grid">
        <div><dt>API 총 토큰</dt><dd>${escapeHtml(formatTokens(total.total_tokens))}</dd></div>
        <div><dt>입력 / 출력 토큰</dt><dd>${escapeHtml(formatTokens(total.input_tokens))} / ${escapeHtml(formatTokens(total.output_tokens))}</dd></div>
        <div><dt>API 요청 / 검색 호출</dt><dd>${escapeHtml(formatTokens(total.requests))} / ${escapeHtml(formatTokens(total.web_search_calls))}회</dd></div>
        <div><dt>신규 검증 단계 토큰</dt><dd>${escapeHtml(formatTokens(extra.total_tokens))}</dd></div>
        ${legacy ? `<div><dt>기존 기록 평균 대비</dt><dd>${escapeHtml(formatDelta(legacy.delta_tokens) + " 토큰 (" + formatDelta(legacy.delta_pct) + "%)")}</dd></div>` : ""}
        ${comparable ? `<div><dt>12/28 동일 단계 대비</dt><dd>${escapeHtml(formatDelta(comparable.delta_tokens) + " 토큰 (" + formatDelta(comparable.delta_pct) + "%)")}</dd></div>` : ""}
      </dl>
      ${assessment ? `<p class="timeline-description">원문 적합성 평가 입력: ${escapeHtml(formatTokens(assessment.actual_input_tokens))} 토큰 · 12/29 기준 ${escapeHtml(formatTokens(assessment.reference_tokens))} 대비 ${escapeHtml(formatDelta(assessment.delta_pct))}% (목표 ${escapeHtml(formatTokens(assessment.target_reduction_pct))}% 절감). 당시 원문 10개 평가값과 비교한 참고 수치이며, 동일 문서·품질 비교를 의미하지 않습니다.</p>` : ""}
      ${recovery && Object.keys(recovery.stages || {}).length ? Object.entries(recovery.stages).map(([key, stage]) =>
        `<p class="timeline-description">${escapeHtml(stageLabels[key] || key)} 1회 평균 입력: ${escapeHtml(formatTokens(stage.actual_input_per_response))} 토큰 · 12/29 실패 실행 참고값 대비 ${escapeHtml(formatDelta(stage.delta_pct))}% (목표 ${escapeHtml(formatTokens(stage.target_input_per_response))} 이하)</p>`
      ).join("") + '<p class="timeline-description">동일 원문·정상 발행본 간 비교가 아니며, 절감 달성은 실제 품질 검증과 함께 판단합니다.</p>' : ""}
      ${sourceRecovery ? `<p class="timeline-description">출처 복구: 이전 후보 ${escapeHtml(formatTokens(sourceRecovery.restored_candidates))}개 · 재확인 ${escapeHtml(formatTokens(sourceRecovery.revalidated))}개 · 재사용 ${escapeHtml(formatTokens(sourceRecovery.reused))}개 · 변경 ${escapeHtml(formatTokens(sourceRecovery.changed))}개 · 접근 불가/제외 ${escapeHtml(formatTokens(sourceRecovery.unavailable))}개 · 추가 검색 ${escapeHtml(formatTokens(sourceRecovery.hosted_search_rounds))}회</p>` : ""}
      <p class="timeline-description">${escapeHtml(completeness)}${legacy || comparable ? " · 기존 12/24~28 평균은 검색 등 일부 미기록 사용량을 제외한 수치입니다." : ""} 실제 청구액 비교가 아닙니다.</p>
      <details><summary>단계별 API 사용량</summary><ul>${rows}</ul>
        <p class="timeline-description">캐시 입력 ${escapeHtml(formatTokens(total.cached_input_tokens))} · 추론 출력 ${escapeHtml(formatTokens(total.reasoning_output_tokens))} 토큰 (전체 토큰에 포함), 요청 실패 ${escapeHtml(formatTokens(total.failed_requests))}회</p>
      </details>
    </div>`;
}

function renderPublishedEntry(entry, reviewOperation) {
  const scheduleLabel = entry.scheduled_for_kst
        ? formatKstTimestamp(entry.scheduled_for_kst)
        : "수동 실행";
      const publicationLabel = entry.publication_pushed_at
        ? "공개 승격 완료"
        : "공개 시각 미기록(기존)";
      return `
        <article class="timeline-card">
          <div class="timeline-heading">
            <strong>${escapeHtml(entry.date || "-")}</strong>
            <span>${escapeHtml(entry.title || "제목 없음")}</span>
            <span class="timeline-state">${escapeHtml(publicationLabel)}</span>
          </div>
          <div class="timeline-links">
            ${actionLink(entry.run_url, "생성 Actions 로그")}
            ${actionLink(entry.publication_run_url, "공개 Actions 로그")}
            ${reviewOperation ? artifactLink(reviewOperation, reviewOperation.human_review_artifact, "휴먼 리뷰 파일(HTML ZIP)", "journal-human-review") : ""}
          </div>
          <dl class="timeline-grid">
            <div><dt>생성 예약</dt><dd>${escapeHtml(scheduleLabel)}</dd></div>
            <div><dt>생성 실제 시작</dt><dd>${escapeHtml(formatKstTimestamp(entry.workflow_started_at))}</dd></div>
            <div><dt>스테이징 저장</dt><dd>${escapeHtml(formatKstTimestamp(entry.catalog_updated_at))}</dd></div>
            <div><dt>공개 목표</dt><dd>${escapeHtml(formatKstTimestamp(entry.publication_target_kst))}</dd></div>
            <div><dt>main 승격</dt><dd>${escapeHtml(formatKstTimestamp(entry.publication_pushed_at))}</dd></div>
            <div><dt>예약 지연</dt><dd>${escapeHtml(formatDuration(entry.scheduler_delay_seconds))}</dd></div>
            <div><dt>환경 준비</dt><dd>${escapeHtml(formatDuration(entry.setup_duration_seconds))}</dd></div>
            <div><dt>생성·검증</dt><dd>${escapeHtml(formatDuration(entry.generation_duration_seconds))}</dd></div>
          </dl>
          ${entry.source_quality ? renderQuality(entry.source_quality) : ""}
          ${renderApiUsage(entry.api_usage)}
        </article>
      `;
}

const OP_STATUS = {
  failed: "실패", cancelled: "취소", timed_out: "시간 초과", staged: "생성 완료 · 공개 대기",
  generated: "생성 완료", generated_local: "생성 완료(공개 미확인)",
  published_verified: "공개 검증 완료", publication_unverified: "공개 상태 미확인",
  skipped: "건너뜀", workflow_completed: "작업 완료 · 상세 미확인", unknown: "상태 미확인",
};
const SLOT_LABEL = { daily: "일일 예약", recovery: "누락일 복구", manual: "수동 실행", legacy: "기존 실행" };
const PHASE_LABEL = {
  date_selection: "발행일 선정", topic_selection: "주제 선정", source_pending: "출처 수집",
  source_ready: "출처 확보", evidence_plan: "작성 근거 계획", writing: "리포트 작성",
  structure: "구조 검사", repair: "부분 보완", review: "사실·근거 검증", render: "HTML/PDF 생성",
  rendered: "렌더링 완료", missing_staged: "게시 대기", promote: "main 승격",
  verify: "Pages 공개 확인", commit: "무결성·커밋", checkout: "저장소 체크아웃",
  workflow: "워크플로우", gate: "예약 게이트", publication: "공개",
};
const QUALITY_LABEL = {
  source_count_below_six: "적격 출처 수 부족", source_language_group_missing: "원문 언어 다양성 부족",
  direct_case_missing: "직접 사례 미확보", case_binding_missing: "사례 근거 연결 부족",
  case_omitted: "직접 사례 생략", plan_coverage_below_target: "작성 근거 계획 부족",
  plan_required_field_missing: "작성 근거 항목 부족", plan_source_coverage: "작성 근거 출처 부족",
  source_usage_plan_missing: "출처 활용 계획 부족", draft_source_unused: "본문 미사용 출처",
  source_gate_zero_qualified: "적격 원문 없음", alternate_topic_selected: "동일 분야 대체 주제",
};
function renderQuality(quality) {
  const codes = Array.isArray(quality.warning_codes) ? quality.warning_codes :
    Array.isArray(quality.warnings) ? [...new Set(quality.warnings.map(w=>w?.code).filter(Boolean))] : [];
  const qualityCodes = codes.filter(c=>c !== "source_language_group_missing");
  const labels = qualityCodes.map(c=>QUALITY_LABEL[c] || c);
  const diversity = quality.language_diversity || quality.metrics?.language_diversity;
  const legacy = quality.legacy_language_observation || codes.includes("source_language_group_missing");
  const result = legacy && !labels.length && quality.result === "PASS_WITH_WARNINGS" ? "PASS" : quality.result;
  const diversityText = diversity && Number.isInteger(diversity.korean) && Number.isInteger(diversity.foreign)
    ? `한국어 ${diversity.korean}개 · 외국어 ${diversity.foreign}개 · 미분류 ${diversity.unknown ?? 0}개`
    : legacy ? "한 언어권 미확보(기존 관찰 기록)" : "미집계";
  return `<p class="timeline-description"><strong>출처 품질:</strong> ${escapeHtml(result)} · 기존 기준 ${escapeHtml(quality.strict_result)}${labels.length ? " · " + escapeHtml(labels.join(", ")) : ""}</p><p class="timeline-description"><strong>언어 다양성(참고 지표):</strong> ${escapeHtml(diversityText)} · 실패 판정 제외</p>`;
}
function artifactLink(entry, artifact, label, namePrefix) {
  if (!artifact || !/^\d{1,20}$/.test(String(entry.run_id)) || !/^\d{1,20}$/.test(String(artifact.id))) return "";
  const expiry = artifact.expires_at ? Date.parse(artifact.expires_at) : NaN;
  if (Number.isFinite(expiry) && expiry <= Date.now()) return `<span>${escapeHtml(label)} (보존 기간 만료)</span>`;
  // Artifact download URLs are authentication-dependent (anonymous requests return
  // 404). The public run summary is a stable entry point to the Artifacts section.
  const attempt = String(entry.run_attempt || "");
  const name = /^\d{1,10}$/.test(attempt) && namePrefix
    ? `${namePrefix}-${entry.run_id}-${attempt}` : "";
  const hint = name ? `GitHub 로그인 후 Artifacts에서 ${name} 선택` : "GitHub 로그인 후 Artifacts에서 해당 파일 선택";
  return `<a href="https://github.com/jona0214-rgb/global-knowledge-journal/actions/runs/${entry.run_id}#artifacts" target="_blank" rel="noopener" title="${escapeHtml(hint)}" aria-label="${escapeHtml(label + ": " + hint)}">${escapeHtml(label)} (Artifacts)</a>`;
}
function renderOperation(entry) {
  const failed = ["failed", "cancelled", "timed_out"].includes(entry.status);
  const kind = entry.kind === "publication" ? "공개" : "생성";
  const status = failed ? kind + " " + OP_STATUS[entry.status] : (OP_STATUS[entry.status] || "상태 미확인");
  const date = entry.selected_date || (entry.selected_dates || []).join(", ") || "대상 날짜 미확인";
  const slot = entry.kind === "publication" ? (entry.event === "schedule" ? "공개 예약" : "수동 공개") : entry.slot === "legacy" && entry.event === "schedule" ? "기존 예약 실행" : SLOT_LABEL[entry.slot] || (entry.event === "workflow_dispatch" ? "수동 실행" : "실행 구분 미확인");
  const decisionLabel = entry.decision_time_basis === "actions_step_completed" ? "실패 단계 종료" : entry.decision_time_basis === "log_error_observed" ? "오류 기록 시각(중단 결정 시각 미확인)" : "중단 결정 시각";
  const quality = entry.source_quality;
  const runNumber = entry.run_number ? "#" + entry.run_number : "";
  return `<article class="timeline-card ${failed ? "timeline-card-failed" : ""}">
    <div class="timeline-heading"><strong>${escapeHtml(date)}</strong>
      <span>${escapeHtml(entry.topic || (entry.kind === "publication" ? "공개 워크플로우" : "주제 미확인"))}</span>
      <span class="timeline-state ${failed ? "timeline-state-failed" : ""}">${escapeHtml(status)}</span>
    </div>
    <div class="timeline-links">${actionLink(entry.run_url, kind + " Actions 로그 " + runNumber)}<span>${escapeHtml(slot)} · 시도 ${escapeHtml(entry.run_attempt || "-")}</span></div>
    <dl class="timeline-grid">
      <div><dt>예정 날짜(KST)</dt><dd>${escapeHtml(entry.scheduled_date || "미확인")}</dd></div>
      <div><dt>실제 대상 날짜</dt><dd>${escapeHtml(date)}</dd></div>
      <div><dt>실행 시작(KST)</dt><dd>${escapeHtml(formatKstTimestamp(entry.started_at_utc))}</dd></div>
      ${failed ? `<div><dt>실패 단계</dt><dd>${escapeHtml(PHASE_LABEL[entry.failure_stage] || entry.failure_stage || "미확인")}</dd></div>
      <div><dt>${escapeHtml(decisionLabel)} (KST)</dt><dd>${escapeHtml(entry.decision_at_utc ? formatKstTimestamp(entry.decision_at_utc) : "미확인")}</dd></div>
      <div><dt>확인 시각(KST)</dt><dd>${escapeHtml(formatKstTimestamp(entry.observed_at_utc || entry.completed_at_utc))}</dd></div>` : `
      <div><dt>main 승격</dt><dd>${escapeHtml(formatKstTimestamp(entry.main_push_completed_at_utc))}</dd></div>
      <div><dt>Pages 확인</dt><dd>${escapeHtml(formatKstTimestamp(entry.pages_verified_at_utc))}</dd></div>`}
    </dl>
    ${failed || entry.reason_code ? `<p class="timeline-failure-reason"><strong>원인:</strong> ${escapeHtml(entry.reason || "미확인")}
      ${entry.reason_code ? `<code>${escapeHtml(entry.reason_code)}</code>` : ""}
      ${entry.failure_field ? ` · 검증 위치: <code>${escapeHtml(entry.failure_field)}</code>` : ""}</p>` : ""}
    ${failed ? `<div class="timeline-links">${artifactLink(entry, entry.details_artifact, "실패 상세 기록(JSON)", entry.kind === "publication" ? "journal-operation-publication" : "journal-operation-generation")}${artifactLink(entry, entry.error_review_artifact, "오류 리포트 검토본(HTML ZIP)", "journal-error-review") || '<span>오류 리포트: 보존본 없음 또는 미확인</span>'}</div>` : ""}
    ${entry.human_review_artifact ? `<div class="timeline-links">${artifactLink(entry, entry.human_review_artifact, "휴먼 리뷰 파일(HTML ZIP)", "journal-human-review")}</div>` : ""}
    ${quality ? renderQuality(quality) : ""}
    ${entry.kind === "publication" && !entry.api_usage ? '<p class="timeline-description">API 사용량: 생성 작업에서 별도 집계</p>' : entry.api_usage ? renderApiUsage(entry.api_usage) : '<p class="timeline-description">API 사용량: 미확인(집계 기록 없음)</p>'}
    ${entry.origin === "actions_log" ? '<p class="timeline-description">기존 Actions 실행 로그에서 확인한 기록입니다. 정확한 중단 결정 시각은 별도 저장되지 않았습니다.</p>' : ""}
    ${entry.origin === "actions_metadata" ? '<p class="timeline-description">Actions 종료 상태만 확인됨. 대상 날짜·정확한 원인·사용량의 상세 기록은 없거나 아직 확인되지 않았습니다.</p>' : ""}
  </article>`;
}
function timeValue(entry, operation) {
  const ms = Date.parse(operation ? (entry.started_at_utc || entry.completed_at_utc || entry.scheduled_date || "") : (entry.workflow_started_at || entry.date || ""));
  return Number.isFinite(ms) ? ms : 0;
}
function renderGenerationHistory(history, operations = [], liveUnavailable = false) {
  const published = Array.isArray(history) ? history.filter(x => x && typeof x === "object") : [];
  const publishedRuns = new Set(published.flatMap(x => [x.run_id ? `${x.run_id}:${x.run_attempt || 1}` : "", x.publication_run_id ? `${x.publication_run_id}:${x.publication_run_attempt || 1}` : ""]).filter(Boolean));
  const reviewOperations = new Map((Array.isArray(operations) ? operations : [])
    .filter(x => x?.run_id && x.kind === "generation" && x.human_review_artifact && !["failed","cancelled","timed_out"].includes(x.status))
    .map(x => [`${x.run_id}:${x.run_attempt || 1}`,x]));
  const unique = new Set();
  const attempts = (Array.isArray(operations) ? operations : []).filter(x => {
    if (!x || typeof x !== "object" || !x.run_id) return false;
    const key = `${x.run_id}:${x.run_attempt || 1}`;
    if (unique.has(key)) return false;
    unique.add(key);
    // A failed attempt remains visible even if a later run published that date.
    return !publishedRuns.has(key) || ["failed","cancelled","timed_out"].includes(x.status);
  });
  const entries = [...published.map(entry=>({entry,operation:false})),...attempts.map(entry=>({entry,operation:true}))]
    .sort((a,b)=>timeValue(b.entry,b.operation)-timeValue(a.entry,a.operation)).slice(0,60);
  generationHistoryEl.classList.remove("loading-card");
  const note=liveUnavailable ? '<p class="timeline-description">최신 실행 이력을 불러오지 못해 저장된 기록을 표시합니다.</p>' : "";
  generationHistoryEl.innerHTML = note + (entries.length ? entries.map(({entry,operation})=>operation?renderOperation(entry):renderPublishedEntry(entry, reviewOperations.get(`${entry.run_id}:${entry.run_attempt || 1}`))).join("") : '<div class="empty">생성·공개 기록이 아직 없습니다.</div>');
}
async function jsonFrom(url) {
  const signal = globalThis.AbortSignal?.timeout?.(7000);
  const response = await fetch(url, {cache:"no-store", ...(signal ? {signal} : {})});
  if (!response.ok) throw new Error("이력 파일을 불러오지 못했습니다.");
  return response.json();
}
async function initLogs() {
  // Live metadata lives on an independent branch, avoiding a race with
  // main/report-staging generation and publication commits. Seed is same-origin.
  const live = "https://raw.githubusercontent.com/jona0214-rgb/global-knowledge-journal/journal-operation-history/public/operation-history.json";
  const [published, operations] = await Promise.allSettled([jsonFrom("public/generation-history.json"), jsonFrom(live)]);
  let attempts = operations.status === "fulfilled" && Array.isArray(operations.value) ? operations.value : null;
  let liveUnavailable = attempts === null || published.status !== "fulfilled";
  try {
    const seed = await jsonFrom("public/operation-history.json");
    if (attempts === null) attempts = seed;
    else if (Array.isArray(seed)) {
      const known = new Map(seed.filter(x=>x?.run_id).map(x=>[`${x.run_id}:${x.run_attempt || 1}`,x]));
      attempts = attempts.map(x => {
        const prior = known.get(`${x?.run_id}:${x?.run_attempt || 1}`);
        return prior ? {...prior, ...x, source_quality: x.source_quality ? {...prior.source_quality,...x.source_quality} : prior.source_quality} : x;
      });
    }
  } catch { if (attempts === null) attempts = []; }
  renderGenerationHistory(published.status === "fulfilled" ? published.value : [], attempts, liveUnavailable);
}
initLogs();
