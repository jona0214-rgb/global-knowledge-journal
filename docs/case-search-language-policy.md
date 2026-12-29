# Case-first retrieval and multilingual original sources

## Operational evidence and boundaries

The isolated 12/29 probe on identity development code had eight eligible context
documents out of ten distinct readable originals, zero A or B case candidates,
and five cache records. The first search had 12 URLs but zero case labels; the
second completed web call had no annotation or tool URLs. The external path
was skipped because six general originals were already satisfied. A stored
Korean Wetlands Society title contained replacement characters. The actual
Suncheon City article route was independently opened and documented restoration
and bird observations, but was not automatically qualified by that trial.

The improvement targets search routing, not weaker source criteria. Maintain
six distinct qualified sources and A firsthand or two independently supported B
accounts, independent claim review, publication integrity, and source attribution.
No historical report edits and no paid request is necessary for these fixtures.

## P0: separate search lanes and bounded recovery

- First response while case missing is case_discovery, not a joint background
  request. It asks for identifiable cases and case-specific original records.
  At most eight candidate URLs are retrieved in the first case lane, including
  case records that may later become background if the evaluator finds no case.
- After qualification, derive case_only when context is satisfied, context_gaps
  when case is verified, or case_and_context when both deficits remain. Mixed
  phase requests separate case and background query slots; actual candidate
  ranking and subsequent gate remain deterministic. If cache already holds a
  qualified case, skip broad case discovery. If both gates pass, stop.
- Candidate names from actual citations (including common markdown labels and
  title case cues) and original document titles are bounded, unverified query
  leads. Model-supplied prose URLs never enter. Completed tool open-page/find
  URLs are leads only, just like cited search URLs. Verify each independently.
- Capture completed action types, actual available query script counts, URL
  counts, newly discovered URLs, phase and no_new_urls. Distinguish no new URLs
  from successful HTTP/API response. Never persist raw search query strings.
- Existing Crossref and Europe PMC optional metadata discovery is activated based
  on either deficit, including case-only after the focused second search. A
  named lead is preferred in metadata queries. Providers remain at most one
  call each per execution; these are not general web search engines and
  non-academic cases still rely on the original web-search phase. No provider
  is treated as firsthand evidence without independent retrieval and review.
- Maximum 2 hosted responses, 3 tools per response, 36 total original retrieval
  attempts including cache, up to 8 external URLs. Reserve 6 slots before
  second search for an unused external fallback; stop safely if no eligible
  case, no new URL, budget exhausted. Existing one targeted assessment recovery
  (4 documents, 12,000 chars, at most 2 targeted expansions) is unchanged.
  The limits do not guarantee that the model will issue the requested distinct
  language queries or that each provider returns candidates.

## P1: international original-language sourcing and Korean reporting

The actual search instruction uses distinct Korean and English search queries
where useful, plus the relevant subject/place original language. Case type hints
cover all ten taxonomy categories. Reserve candidate slots for both scripts if
actual citation titles permit without displacing stronger case leads. After
retrieval, classify language groups conservatively from script and declared
language metadata; this is a routing/observation heuristic, not language proof
or quality rank. Log query scripts and qualified/selected original language
groups. Among already qualified documents preserve the A/B case set and choose
both Korean and non-Korean when available; do not enforce an artificial quota
or make more paid calls just to reach it.

The Korean report summarizes and translates actual foreign originals, preserving
numbers, units, entities, terminology, qualification, negation, uncertainty,
causal direction and limits. Sources keep original title, publisher and URL;
quotation retains original-language summary with Korean translation, no extra
visible labels. A clearly foreign-script-only original cannot be presented as
a Korean-source quotation. Mixed-language sources are judged against actual
selected passages by the existing independent whole and claim review. No
additional translation API stage, no forced paper-only source policy.

## P1: encoding and cache

Strict bounded decoding uses BOM, HTTP/HTML declaration, UTF-8, and a conservative
Hangul-supported CP949/EUC-KR fallback; supports explicit common Japanese,
Chinese and European encodings. No replacement decoding. Reject undecodable
body or damaged metadata title/publisher; use verified content heading if
site-only title, not a fabricated title. Reject cache entries with replacement
characters. Preserve confirmed public Suncheon document selector combination
mode=view + numeric seq only on the exact press-release path, with both keys
required. All existing signed/unknown/sensitive query rejection and exact fresh
identity/digest/anchor revalidation remain. Cache v5 invalidates previous
incompatible checkpoints. No unsafe parameters or raw passages persisted.

## Verification and measurements

Unit tests reproduce previous zero-case / eight-context scenario, empty second
search and actual case fallback, bounded and fail-closed behavior, original
language selection and query diagnostics, CP949 and Shift-JIS originals,
damaged and masthead-only title rejection, public selector rules, and foreign
quotation misclassification. Synthetic inputs and mocked semantic decisions do
not demonstrate live retrieval/LLM correctness. Next explicitly approved
source-only run should compare A/B case success, six-source pass, candidate and
language mix, cache eligibility vs stored, and measured source-stage tokens to
previous 54,080 total / 32,441 assessor input on different source sets. Targets
of about 45,000 source-stage tokens and 25,000 assessment input for comparable
8–10 assessed documents are experimental, not quality gates or guaranteed cost.
