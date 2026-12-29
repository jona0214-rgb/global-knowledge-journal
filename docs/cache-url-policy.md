# Source cache URL normalization (schema v3)

## Observed failure and objective

12/29 C5 result: 24 attempted URLs, seven independently read and qualified
originals, zero source registry entries and zero attempt-history entries.
The prior public_url helper rejected **every** nonempty query, including
tracking parameters. The failed run did not retain raw candidate URLs, so
the precise reasons for its individual URLs are not proven. Historical
report URLs include utm_source, public ISBN, institution document selectors,
and an ambiguous key. This change addresses the diagnosed policy defect
without relaxing source quality or storing credentials. It does not repair
historical reports or reconstruct missing checkpoints.

## Decision matrix

- Clean public HTTPS: eligible for metadata-only cache (all existing source
  qualification, identity, DOI, digest and anchor gates still apply).
- Recognized tracking-only query, including utm_* and gclid/fbclid:
  remove tracking parameters; normalize cache key; fetch the original URL
  supplied by the search tool for current evaluation, not a synthesized URL.
- Public document selector: preserve exact encoded selector and order **only**
  with a route-specific allowlist and narrow value grammar. Examples:
  Harvard UP catalog ISBN (10/13 digits), KIF research seq, BOK menuNo, EPA
  NEPIS Dockey. Unknown hosts or routes are not automatically approved.
- Credential/session/token/signed, ambiguous (including generic key), duplicate
  functional selector, malformed encoding or undeclared query: exclude URL
  from registry. Keep only SHA-256 of the attempted URL and controlled outcome
  reason, not parameter names/values. No hash-only row enters search history.
- If either source URL or final redirect URL is unsafe, do not cache the entry.
  The valid live document is not rejected solely because cache storage fails.

## Cache reuse and limits

Cache-safe URL identity deduplicates tracking variants within a run; actual
retrieval still uses the original search candidate. On a later run, independently
retrieve the stored safe URL via the unchanged pinned public HTTPS, redirect
and DOI checks. The resulting current extracted text SHA-256, normalized final
URL, bibliographic identity digest, DOI status/identifier, and exact 45–240
character qualification anchor must match. Otherwise invalidate the prior
assessment, and requalify a readable changed original if needed. A cache entry
is **never** evidence itself. Entry TTL, maximum 72 entries, 144 attempt
records, 256 KiB/file, seven-day artifact retention, 36 current URL attempts
and two hosted search rounds unchanged. Schema v3 plus updated policy hash
reject incompatible old artifacts.

## Diagnostics and acceptance

Record distinct candidate registration outcomes (stored_clean,
stored_normalized, stored_public_selector or controlled source/final URL,
identity, digest, anchor, title/publisher, case and DOI rejection reasons).
Log metadata-only URL policy counts, public/hash-only attempt counts, and
stored/reused/changed/unavailable counts. Repeat callback saves do not inflate
registration counts. Never print or persist rejected raw URL values.
URL policy counts summarize bounded attempt history, including restored records;
registration outcomes summarize this execution.

Acceptance tests include tracking removal, functional selector preservation,
unsafe or unknown query exclusion, no leaked secrets, correct fresh normalized
revalidation, content/identity/DOI change invalidation, and mock seven qualified
tracking URLs preserved. Matching six restored originals need no hosted search
or paid source qualification. This is a controlled fixture, not measured API
savings. Real retry diagnostics should report qualified vs cache-eligible vs
registered, and actual savings only after a subsequent run successfully reuses
matched originals. Target: 100% cache-eligible qualified originals registered;
zero unsafe URL values persisted; no unverified reuse.

## Follow-up schema v4

The URL policy is unchanged. The source cache now retains the minimal verified publisher identity record and includes source-owned identity/attribution records and title-heading evidence in its revalidation digest. v3 artifacts are rejected as incompatible. No raw site chrome or contact details are persisted.

## Follow-up schema v5

Strict original encoding/title verification rejects replacement characters, even
if prior qualification accepted them. The verified public Suncheon government
press-release path requires the complete `mode=view` plus numeric `seq` selector
pair. Other unknown/sensitive query keys remain hash-only. Schema v4 checkpoints
must be acquired/requalified under v5; no historical output is changed.
