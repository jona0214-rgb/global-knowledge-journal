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
  const seconds = Number(totalSeconds);
  if (!Number.isFinite(seconds) || seconds < 0) {
    return "-";
  }
  const minutes = Math.floor(seconds / 60);
  const remainder = Math.round(seconds % 60);
  return minutes > 0 ? `${minutes}분 ${remainder}초` : `${remainder}초`;
}

function actionLink(url, label) {
  return url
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
  if (!usage || !usage.totals || !usage.comparison) {
    return '<p class="timeline-description">API 사용량: 미집계(기존 기록)</p>';
  }
  const total = usage.totals;
  const legacy = usage.comparison.legacy_logged_mean;
  const comparable = usage.comparison.legacy_20261228_comparable;
  const extra = usage.new_verification_stages || {};
  const assessment = usage.comparison.source_assessment_input_reference;
  const recovery = usage.comparison.writer_recovery_reference;
  const sourceRecovery = usage.source_recovery;
  const stageLabels = {
    research: "출처 검색", source_assessment: "원문 적합성 검증", evidence_plan: "작성 근거 계획", writing: "리포트 작성",
    repair: "문단 보완", whole_review: "전체 리포트 검토", claim_review: "개별 주장 검증",
    topic_selection: "주제 후보 보충", other: "기타"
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
        <div><dt>기존 기록 평균 대비</dt><dd>${legacy ? escapeHtml(formatDelta(legacy.delta_tokens) + " 토큰 (" + formatDelta(legacy.delta_pct) + "%)") : "-"}</dd></div>
        <div><dt>12/28 동일 단계 대비</dt><dd>${comparable ? escapeHtml(formatDelta(comparable.delta_tokens) + " 토큰 (" + formatDelta(comparable.delta_pct) + "%)") : "-"}</dd></div>
      </dl>
      ${assessment ? `<p class="timeline-description">원문 적합성 평가 입력: ${escapeHtml(formatTokens(assessment.actual_input_tokens))} 토큰 · 12/29 기준 ${escapeHtml(formatTokens(assessment.reference_tokens))} 대비 ${escapeHtml(formatDelta(assessment.delta_pct))}% (목표 ${escapeHtml(formatTokens(assessment.target_reduction_pct))}% 절감). 당시 원문 10개 평가값과 비교한 참고 수치이며, 동일 문서·품질 비교를 의미하지 않습니다.</p>` : ""}
      ${recovery && Object.keys(recovery.stages || {}).length ? Object.entries(recovery.stages).map(([key, stage]) =>
        `<p class="timeline-description">${escapeHtml(stageLabels[key] || key)} 1회 평균 입력: ${escapeHtml(formatTokens(stage.actual_input_per_response))} 토큰 · 12/29 실패 실행 참고값 대비 ${escapeHtml(formatDelta(stage.delta_pct))}% (목표 ${escapeHtml(formatTokens(stage.target_input_per_response))} 이하)</p>`
      ).join("") + '<p class="timeline-description">동일 원문·정상 발행본 간 비교가 아니며, 절감 달성은 실제 품질 검증과 함께 판단합니다.</p>' : ""}
      ${sourceRecovery ? `<p class="timeline-description">출처 복구: 이전 후보 ${escapeHtml(formatTokens(sourceRecovery.restored_candidates))}개 · 재확인 ${escapeHtml(formatTokens(sourceRecovery.revalidated))}개 · 재사용 ${escapeHtml(formatTokens(sourceRecovery.reused))}개 · 변경 ${escapeHtml(formatTokens(sourceRecovery.changed))}개 · 접근 불가/제외 ${escapeHtml(formatTokens(sourceRecovery.unavailable))}개 · 추가 검색 ${escapeHtml(formatTokens(sourceRecovery.hosted_search_rounds))}회</p>` : ""}
      <p class="timeline-description">${escapeHtml(completeness)} · 기존 12/24~28 평균은 검색 등 일부 미기록 사용량을 제외한 수치입니다. 실제 청구액 비교가 아닙니다.</p>
      <details><summary>단계별 API 사용량</summary><ul>${rows}</ul>
        <p class="timeline-description">캐시 입력 ${escapeHtml(formatTokens(total.cached_input_tokens))} · 추론 출력 ${escapeHtml(formatTokens(total.reasoning_output_tokens))} 토큰 (전체 토큰에 포함), 요청 실패 ${escapeHtml(formatTokens(total.failed_requests))}회</p>
      </details>
    </div>`;
}

function renderGenerationHistory(history) {
  const entries = Array.isArray(history)
    ? history.filter((item) => item && typeof item === "object").slice(0, 30)
    : [];

  generationHistoryEl.classList.remove("loading-card");
  if (entries.length === 0) {
    generationHistoryEl.innerHTML = `
      <div class="empty">자동 생성 기록이 아직 없습니다.</div>
    `;
    return;
  }

  generationHistoryEl.innerHTML = entries
    .map((entry) => {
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
          ${renderApiUsage(entry.api_usage)}
        </article>
      `;
    })
    .join("");
}

async function initLogs() {
  try {
    const response = await fetch("public/generation-history.json", {
      cache: "no-store",
    });
    if (!response.ok) {
      throw new Error("생성 이력 파일을 불러오지 못했습니다.");
    }
    renderGenerationHistory(await response.json());
  } catch (error) {
    console.error(error);
    generationHistoryEl.classList.remove("loading-card");
    generationHistoryEl.innerHTML = `
      <div class="empty">${escapeHtml(error.message)}</div>
    `;
  }
}

initLogs();
