# Source discovery and work identity (development, 2026-12-31)

Source-only web-archiving test run 52896628777: 16 URLs allocated, five readable
views, three eligible views, zero accepted direct cases, 37,951 paid tokens.
Two portal URLs contained the same KCI official article ID ART001676835. The
original fallback catalogue applied only to wetlands. The first hosted response
retrieved Korean KCI sources; the second tool response supplied no URLs. Crossref
metadata candidates failed original access (HTTPS policy, timeouts, redirects).
The actual topic pool exhaustion is a separate issue: the source-only test used
an in-memory trial topic and did not modify the schedule or production topic DB.

## Work identity, not URL identity

- Exact public KCI detail selectors, verified DOI, and a complete exact source-owned
  bibliographic tuple (title, authors, year, journal/publisher) identify a work.
  Title alone is never sufficient. Distinct verified strong IDs are not merged
  merely because the bibliographic tuple happens to match. Near-duplicate body
  screening and existing DOI/retraction checks remain.
- Group known candidate aliases before network retrieval; try the next public
  URL if the first fails. A successful read skips duplicate locations; if its
  eligibility fails, a bounded single alternate requalification path can reopen
  up to three allocated aliases, without extending the global 36 URL allocation.
- Count independent works before AI, in the cache, and before final six-source
  selection. The public evidence manifest includes recomputable work IDs. Reject
  duplicate work IDs from the new manifest; historical bundles are unchanged.
- An alternate URL is just a fresh-read candidate, not shared document text or
  transferred case proof. Save only validated public HTTPS selectors; sensitive
  URL handling, public IP pinning and redirect checks are unchanged. If the cached
  URL changes or fails, use a bounded fresh original alternate and requalify it.
- The source policy fingerprint changes; cache health and classification are not
  silently imported across a new source policy.

## Routing

- All ten taxonomy categories now expose Korean and non-Korean institution/domain
  and official record-type guidance. It guides search, not automatic eligibility
  or an exclusive domain filter. Existing wetland examples remain; independently
  reviewed web-archive and building records add exact topic-scoped public leads.
- Each hosted search response has a distinct assigned query script. When a search
  response ignores the requested script, the next call targets the actually absent
  script. Log observed query script count and whether the requested script occurred.
  Prefer both languages if available without a hard language quota. Stop immediately
  once the six-source and direct-case gate is satisfied; paid search remains bounded
  at two responses and three tools/response.
- Official topic-specific leads are attempted before general bibliographic fallback;
  no guessed article URLs. For archival/cultural disciplines, Library of Congress
  JSON public collections search is an additional metadata provider (one call, no
  authentication). Historical http item IDs are mapped to HTTPS **only** for the
  documented fixed LOC item/collections/resource namespace. All candidates still
  pass the original retrieval and publisher/quality/case gate.
- Crossref requests DOI/title/type/resource/link, uses checked public HTTPS original
  locations plus DOI resolver (each counted against global URL allocation). Never
  fetch HTTP redirects, gated content or credential/signed query URLs as fallback.
- Log hashed candidate URL identity, host, route, duplicate decision, failed retrieval
  stage (initial URL policy, redirect policy, HTTP response, content, DOI, title),
  publisher evaluation and source/alias counts. Do not log original text, secrets or
  raw unapproved URLs. New manifest work identity version 1 is separate from case
  evidence policy version 3. Existing factual/number/status/claim gates unchanged.

## Tests

Actual prior KCI aliases are replayed independently on a read-only runner; exact
official candidates and live public metadata routes are checked without paid
OpenAI or report generation. Mock tests exercise ID collisions, safe cache alias,
up-to-one rejected landing alias retry, distinct authors/DOIs, earliest official
path, missing-script correction, HTTPS metadata locations and final work-ID
manifest verification. The next paid source-only/full trial must use another
major-field topic rather than repeating full wetland or architecture reports.
