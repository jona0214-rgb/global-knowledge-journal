# Separate document identity, body evidence and origin (P0/P1)

## Actual retest and root cause

Run #319: ten model-accepted source rows reached a verified core passage but
failed publisher-not-in-original-passage. Seven public URLs could be recovered;
five unsafe URLs were retained only as hashes. Live DOM inspection showed
four pages with a legal institution name in header/footer but absent from
the kept body (three Korean Wetland conservation association pages and a
Korean Wetlands Society page); Gangneung tourism association name also
appeared in a generic footer retained by the older parser, so a wrongly
selected body passage can fail; Ansan city hall copyright is separate from
the article's attribution to the Upo Wetland cyber ecology park. The KBR
wetland page had empty HTML title and actual document heading. Direct pinned
HTTPS reproduction from the development host failed DNS, so prior exact raw
bytes/model responses were not available. This is evidence of structural
failure, not a claim that all ten should have qualified.

## P0 — Identity-only evidence

- Preserve existing independent HTTPS retrieval, DOI/retraction and actual
  body text evidence. A separate bounded, non-executing HTML parser extracts
  publisher/operating entity from explicit masthead/imprint labels,
  organization copyright, corroborated site label, title-bound JSON-LD
  publisher, or explicit publisher meta. PDF imprint uses front matter.
  Existing citation journal/publisher and DOI metadata remain preferred;
  site title/application-name are only hints until corroborated by actual
  visible page identity. Do not infer from domain, hosting vendor, generic
  organization references, hidden nodes or unrelated JSON-LD.
- Identity records contain the exact named organization, role, extraction
  method and deterministic hash/ID, never whole footer content, personal
  representative details, email, phone, registration or address. Model gets
  source-key-scoped identity IDs separate from original body passage aliases.
  A uniquely code-verified publisher is locked; wrong model-provided names/IDs
  cannot override it, and conflicting strong identities fail closed.
  If neither metadata nor identity extraction works, require a separately
  selected actual body passage with explicit publisher imprint rather than
  just a name mentioned in the body.
- Publisher, site operator/rights holder, and attributed origin names are
  separate roles. Source-owned identity evidence is not claim evidence.
  Header/footer and common site chrome are excluded from body passages.

## P1 — Title and independence

- Prefer verified bibliographic title; if missing or title is a corroborated
  masthead-only label, use the unique non-navigation H1/H2/H3 matching the
  retained article text. Ambiguous headings are not guessed. An identified
  heading is not proof of publisher or source reliability.
- Store concise, explicitly attributed original source names separately,
  including strong whole-article attribution when actually marked as such.
  Do not confuse cited source, host site and publisher. Externally attributed
  whole-article republication cannot be A-grade firsthand. Independent B
  accounts cannot share an explicit article origin, reproduce the other's
  publisher/origin, or use the same normalized publisher. Whole/claim review
  still independently verifies semantic case support.
- Deduplicate exact canonical URL, original extracted text hash, DOI, and very
  close normalized long body text (12-character shingles, Jaccard >=0.90 and
  length ratio >=0.8; only sufficiently long/diverse documents). A mirror
  cannot count as an additional original; distinct same-publisher documents
  can remain as context but cannot be independent B corroboration.
- New evidence manifests carry identity_evidence_version=1 with publisher
  identity record and explicit origin metadata; current publication gate
  verifies the record and the existing six-source, A/B case, passage, claim,
  artifact and source-binding gates. Old unmodified bundles are supported by
  the historical verifier. No historical report change.
- Cache schema v4 keeps minimal publisher proof, includes current identity
  records and verified heading in digest, and revalidates actual current
  original, identity and anchor before reuse. Tracking URL normalization,
  TTL/retention, retrieval cap and token/recovery caps unchanged.

## Acceptance

Six synthetic fixtures replicate observed legal masthead/footer, generic
footer, copyright and cited-source layouts, with mock semantic decisions,
and verify identity gate success without changing claim body text/digest.
Reject hidden/fake, conflicting, host-only, unrelated structured metadata,
unverified publisher ID and mere cited organization. Blank heading fallback
must not bypass publisher verification. Test shared-origin and mirror
rejections, cache identity changes even with identical original body, and
publication identity gate. This tests deterministic plumbing, not actual
model judgment or actual live-source qualification. Confirm real origination
and relevance in the next authorized operational run; no paid API during
development.
