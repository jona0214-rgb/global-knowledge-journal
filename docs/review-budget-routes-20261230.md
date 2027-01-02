# Journal verification budget and evidence routing — 2026-12-30

## Production-like isolated test baseline (run 52677652082)
- Reused originals 8/8, final 6 sources, direct case 1, 12/12 outline, whole review passed.
- 202 units: 151 supported + 32 nonclaims = 183 complete, 19 unresolved, 0 unreviewed. 13 locations exceeded the former 12-location round cap; no semantic repair call occurred.
- 5 title/heading issues, 5 numeric mismatch units, 9 other evidence issues. No retained draft: the actual wording of rejected units cannot be reconstructed.
- 340,060 total tokens, 320,070 input, 19,990 output, 29 requests. Length repair 24,428 (−61.4% vs 63,286); claim review 224,223 (+47.4%). Full views 12/21 requests, 153,397/214,978 claim input tokens (71.4%). Flow expansion 23,635 and table batch 24,758 input tokens.
- No new search, qualification or report publication.

## Changes
- Remove global repair-location cap. Exact code-owned repair locations, up to 6 per call, prioritize case/number/causality then evidence then editorial. Two semantic rounds and 32 claim requests remain; max 6 repair/quotation calls per budgeted run. Scope-limited optional sentence removal on final round only if structural minimum holds; no deletion of mandatory case or source. Unresolved, malformed, or unlocalized actual factual issues still block.
- Budget guard defaults: estimated + measured 400,000 tokens, 60,000 initial reserve, 35,000 final review reserve during repair, 2,100 seconds. Configurable via REPORT_API_TOKEN_BUDGET, REPORT_API_REPAIR_RESERVE, REPORT_API_TIME_BUDGET_SECONDS, REPORT_API_CLAIM_REPAIR_CALLS. Before request estimate includes inputs/schema/output ceiling; actual ledger checked afterward. SDK internal retries disabled while guard active. Estimate is not a guaranteed billed upper bound; budget exhaustion explicit failure log, no retry/regeneration.
- Exact neutral editorial labels only: table ordinal removed from empirical routing only for its matching table ID; canonical table_4 (further reading), known neutral table titles/05 heading are factual nonclaims. Factual title can be replaced with a neutral code-owned title on rejection, without exempting its rows or body.
- Literal numeric lookup to prioritize candidate passages. Decimal spelling normalization only (12.0=12); no inferred unit or percent conversion. Numeric mismatch can get one focused re-selection if original allowed documents contain matching literals and compact evidence differs; independent verifier must support correct subject, period and unit, no automatic approval.
- Writer returns transient draft_evidence_routes (paragraph, table row, each flow edge and caption) selecting code-owned request-local aliases. Invalid/wrong-scope, incomplete flow or stale changed text routes discarded. Route candidates restrict initial packet only; failed narrow review expands to all original allowed sources. Group compatible small source routes to reduce calls; high-risk cases still get full scoped original context. Whole review still reads actual full originals independently. Source qualification/cache fingerprint unchanged.
- New routes are runner-local only; removed from public report JSON and source evidence serialization. Exact claim audit coverage and existing publication gates preserved.
- Actual token target <=300k; individual verification input reduction >=30% target, not a proven result. Real API test only on separate approval.

## Verification
- Exact 19 logged issue IDs / 13 slots replay on synthetic text; neutralize 5 title fields, remaining 8 repair targets in bounded batches.
- 202 synthetic units all assessed, 183 unchanged audit records reused, 19 corrected independently in mock replay.
- Regression: budget reservation and call limit prevent dispatch; matching table ordinal versus factual title; actual alias scope and stale routes; rejected narrow route expands; full numeric proof and no numeric auto-approval; optional pruning/flow repair; existing tests and CI.
- No paid model calls, no main or historical report modifications.

## 2027-01-02 운영 임시 상향
- 검증 안정화 및 실제 발행 표본 확보를 우선하여 daily-report.yml의 REPORT_API_TOKEN_BUDGET을 800000으로 명시한다(실행별 추정/실측 안전 한도, 40만→80만). 로컬 기본값 40만, 기존 6만 토큰/35분/부분 보완 호출 제한 및 모든 검증·발행 게이트는 유지한다. 실제 사용량과 실패·성공을 계속 기록하고, 운영 안정화 이후 단계별 토큰 최적화 및 한도 하향을 검토한다. 예산 상한은 청구액 보장 또는 목표 사용량이 아니다.
