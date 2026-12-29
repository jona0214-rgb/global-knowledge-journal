# Source recovery checkpoint — C1–C4

Development baseline: main `1551255d40994b82f07b347a5c2b872970c59c63` (P0/P1).
No historical report, publication schedule, model, or source quality threshold change.
No additional paid OpenAI generation is performed by this development trial.

## Why

On December 29, one run obtained 17 readable originals, 11 qualified including
two direct case sources, and selected six. It failed during writing/review.
A subsequent independent run found nine qualified originals, no direct case source,
and stopped before writing. We should not discard verified source acquisition after
an unrelated writer/reviewer failure.

## Storage and lifecycle

Existing scheduled/explicit main Daily generation workflow uses the GitHub-hosted
runner's temporary directory. The workflow obtains its own restricted
`actions: read` token for restoration. Two allowlisted JSON files are stored in
`journal-source-state-RUN_ID-RUN_ATTEMPT` Artifacts, retained seven days:

- `source_registry.json`: date, hashed exact topic/category selection,
  qualification policy/model fingerprint, producer run/attempt. Each eligible
  public source entry contains canonical source/final URL, title, publisher,
  source kind and explicit case role/name/origin, DOI/status, qualified-at, original extracted text digest,
  bibliographic identity digest, qualification anchor SHA-256 and exact original
  offsets, last-selected flag. All eligible candidates are retained (up to 72),
  not only the six selected. Entries expire three days after **original**
  qualification, not every revalidation.
- `recovery_state.json`: matching context, registry file hash, last phase and
  controlled error code/type, missing source/case count, attempted safe public
  URLs or hash-only identities and controlled URL/rejection reasons, search routes/counts, attempt numbers, source reuse metrics,
  recorded API usage by unique run+attempt and cumulative observed totals.

Files are saved atomically after discovered batches, successful compact
qualification (even if later expanded qualification fails), revalidation,
source selection and each major subsequent phase. The job uploads the two
files on normal success or failure, including writer/reviewer/PDF failures.
The files are outside repository and report output folders. No raw document,
copied source passage, search response, manuscript, scope text, API token,
signed/credential/unknown query URL, or full metadata is uploaded. Known public document selectors are allowed only on explicit public routes with narrow value validation. The old diagnostic artifact is
not a source registry and is not consumed by this feature.

A process/runner abruptly killed before artifact upload may lose the latest
checkpoint. This version is not a durable mid-job transactional database.
If no eligible artifact is available, fresh research is used without relaxing
the final gate. P2/P3 grouped manuscript repair and durable draft/PDF checkpoints
remain separate.

## Restore and revalidation

1. Only Daily workflow runs for the same repository, original head repository,
   workflow ID, `main` branch, schedule or manual main trigger are eligible.
   Never consume fork or PR artifacts. The downloader with bounded run/artifact
   count fetches an immutable earlier-attempt artifact by ID and checks SHA-256
   against authenticated GitHub metadata. The archive must contain exactly the
   two small regular files, no extra path, traversal or symlink. The GitHub token
   is never forwarded to a signed storage URL; only the GitHub API gets it.
2. Effective report date and the **selected topic/category hash** (after existing
   topic/date selection), source-policy fingerprint and linked registry/state
   digest must agree, and record age must be valid. Multiple trusted snapshots
   are merged chronologically; explicit newer invalidations win. A state from an
   independent newer run that did not see older candidates does not silently
   erase them. Usage totals de-duplicate by run ID and attempt; missing historical
   records are not counted as zero billed usage.
3. Restore selected originals first and prioritize case-qualified sources, re-read up to
   twelve candidates in two bounded batches from the actual publicly accessible
   source using existing pinned public HTTPS retrieval. The source title is
   derived from current publisher metadata, not blindly supplied from the cache.
   Recheck actual DOI/Crossref status; compare original normalized extracted
   document hash, current bibliographic identity and exact original anchor
   slice/digest. Only identical, unexpired, previously qualified records under
   an unchanged source policy can skip the **source suitability assessment**.
   Current originals are attached in memory; cache records alone are never
   evidence for a claim. Changed readable originals go through existing paid
   source qualification only if unchanged originals cannot supply the required
   set. Inaccessible/withdrawn/retracted/identity-unverified originals are not
   used. Cache schema v3 normalizes tracking-only parameters such as utm_source
   and gclid, preserves only explicitly permitted public document selectors
   (route and value grammar), and rejects unsafe, ambiguous or unknown
   parameters. A changed normalized destination is never treated as the
   proven original: re-fetch from the safe cached URL and compare original
   digest, bibliographic identity, DOI and exact anchor. Original live
   retrieval is unchanged. A blocked URL is represented in state by its
   SHA-256 and controlled reason only, never sent to search history. See
   [URL policy](cache-url-policy.md).
4. Deduplicate canonical URL, original hash and DOI using the existing gate.
   If six distinct qualified originals with a verified real case (one A-grade
   original or two independent B-grade accounts of the same case) are obtained,
   return immediately without a paid search/qualification call.
   Otherwise direct remaining search toward deficient roles; with six or more
   qualified context sources but no verified case, search the named case and
   missing firsthand or independent corroborating documents. Prior search status is
   guidance, not proof or permanent blacklist. The existing maximum 36
   different URL retrievals includes restored candidates, two hosted search
   rounds and external metadata fallback.
5. Preserve source metadata on failure. Authoring, evidence plan, whole review,
   every claim/number/source association and publication gate remain unchanged.
   No cache record means pass, and no new retry schedules or automatic external
   calls are assigned by this feature.

## Validation, KPI and limitations

- Mock complete hit: eleven qualified original records saved, six selected
  originals freshly read, **zero** hosted search and **zero** source assessment
  requests. No source text included in checkpoint.
- Mock nine qualified context originals, zero direct case: only one hosted
  search for direct case and one new source assessment; previously accepted
  unchanged originals not reassessed.
- Changed original requalified, inaccessible direct original excluded,
  missing direct gate blocks, wrong topic/date/policy/expired/corrupt snapshot
  excluded, new tombstone wins, duplicate body cannot satisfy six sources,
  36 retrieval cap across cache/new search, compact acceptance survives
  expanded response failure, source-gate failure records phase/usage.
- Wrong workflow/ref/fork/PR/current or future attempt, expired/digest mismatch,
  unsafe archive and storage destinations rejected.
- Development-only CI transport test uploads a metadata-only dummy Artifact,
  downloads the real archive through GitHub API, verifies actual archive digest
  and strict restoration. Its name is deliberately different from production
  artifacts and will never enter the production recovery registry.

Future actual usage: record restored/revalidated/reused/changed/unavailable
counts, extra hosted searches, and actual source assessment/research tokens in
existing API ledger, per-attempt state and public log view. On a perfect hit
61,288 previously observed research+assessment tokens could be avoided, but
actual savings depend on source availability and identity stability. No savings
are claimed for writer/plan/review; no successful report has yet used this
cache. Partial-hit target: at least 50% reduction in matched source-stage costs.
Current historical reports and old retries have no eligible registry; they
cannot be reliably reconstructed. New workflow steps take effect for newly
started workflows using the updated workflow definition after an authorized
main merge; rerunning an older workflow may use its original YAML.

GitHub documentation: [artifacts](https://docs.github.com/en/actions/concepts/workflows-and-actions/workflow-artifacts),
[access](https://docs.github.com/en/actions/how-tos/manage-workflow-runs/download-workflow-artifacts),
[artifact REST API](https://docs.github.com/en/rest/actions/artifacts).
