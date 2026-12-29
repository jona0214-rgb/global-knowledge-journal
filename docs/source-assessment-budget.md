# Source assessment optimization — 2026-12-29

## Observed reference

The first live post-PR #23 run (GitHub Actions run 52428617324, job 162191190316)
retrieved ten originals and spent 39,493 input / 396 output tokens in one source
qualification call. Three sources qualified, and no direct case source qualified.
This is a real observed reference, not a matched comparison corpus or proof of a
quality difference.

## Policy

- Keep six independently retrieved, distinct, qualified originals, including a
  direct case source; retain exact passage, DOI/identity, retraction, section,
  claim, translation and publication checks.
- Retrieve the same original text and retain its original hash. Only the source
  qualification request uses exact compact windows, no model-produced summaries.
  If the model cannot decide from the windows, at most two full bounded source
  texts may be reassessed per generation. Other available sources or a targeted
  search are used instead of treating incomplete evidence as verified.
- The final writer and independent source/claim verification use the unchanged
  original document packets. Metadata APIs only discover candidates.
- Source search: first hosted search, optional Crossref/Europe PMC metadata
  fallback, at most one more hosted search; no more than 36 original fetch
  candidates across the paths. Stop promptly once the existing source gate passes.
- Log source counts, rejection reasons, compact/expanded bytes and measured
  source-assessment input tokens; target a 50% reduction versus the reference
  while evaluating document counts and actual outcomes separately.

## Offline budget benchmark

Ten synthetic wetland documents from `tests/test_source_assessment.py` (21,894
characters of original text each), serialized as the previous full payload and
new qualification payload. Local tokenizer `o200k_base`, selected by
`tiktoken.encoding_for_model("gpt-4.1-mini")`, no model request:

| Payload | Estimated user-message tokens | Reduction |
| --- | ---: | ---: |
| Previous full inputs | 40,494 | — |
| Compact assessment | 8,654 | 78.6% |
| Compact + two full expansions | 15,422 | 61.9% |

These are token counts for serialized synthetic user payloads, not server-billed
input, prompt/schema overhead, search charges or an actual generation result.
The real source selection and semantic accuracy require live validation. The
synthetic and regression tests verify that original hashes and downstream text
are unchanged, missing/fabricated anchors cannot pass, and expansion/metadata
fallback cannot bypass qualification.

The local cloud environment returned DNS resolution errors on both real public
metadata endpoints. Provider parsing, routing, failure behavior and continued
qualification were tested with fixtures. Do not claim successful live retrieval
from those providers until the operating runner verifies it.

## 2026-12-29 follow-up

The operating #318 response revealed combined eligibility failures and missing decisions. The successor policy moves source qualification to code-owned passage IDs and fixed document-key decisions, preserves verified context on case-only issues, and limits repair to bounded targeted excerpts. See [source qualification v2](source-qualification-v2.md). Earlier full-expansion budget documentation is historical.
