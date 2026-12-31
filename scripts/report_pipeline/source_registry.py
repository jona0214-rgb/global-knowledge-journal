"""Short-lived, metadata-only cross-run source checkpoint (never original text)."""
from __future__ import annotations

from collections import Counter
from datetime import date, datetime, timedelta, timezone
import hashlib
import inspect
from .text_integrity import usable_text
from .source_search_policy import language_counts
import json
import os
from pathlib import Path
import re

from .json_store import save_json_atomic
from .source_documents import SOURCE_KINDS, GAP, MAX_TEXT, normalized_text, unique_documents
from .work_identity import work_keys,entry_keys,same_entry,same_work,valid_saved_keys,public_aliases
from .source_assessment import BIBLIOGRAPHY
from .case_evidence import valid_case, empty_case, qualified_case
from .cache_url import public_url, normalize_cache_url, attempt_key, URL_REASONS
from .document_identity import metadata_records, publisher_proof, source_origins, make_record, valid_publisher_proof, verify_publisher_proof, body_publisher_is_explicit

from .case_reassessment import proof_valid

VERSION = 8
MAX_AGE = timedelta(days=3)
MAX_ENTRIES = 72
MAX_ATTEMPT_HISTORY = 144
MAX_FILE_BYTES = 256*1024
REGISTRY = "source_registry.json"
STATE = "recovery_state.json"
FILES = {REGISTRY, STATE}
HEX = re.compile(r"^[0-9a-f]{64}$")
SAFE_LABEL = re.compile(r"^[A-Za-z0-9_. :/-]{1,100}$")
STATUS = {"attempted", "read", "unavailable", "not_qualified", "qualified", "reused", "changed", "duplicate_alias"}
PHASES = {"source_pending", "source_ready", "evidence_plan", "writing", "structure", "repair", "review", "render", "rendered", "failed"}


def utcnow():
    return datetime.now(timezone.utc)


def timestamp(value, now):
    try:
        parsed = datetime.fromisoformat(value)
        if parsed.tzinfo is None or parsed > now + timedelta(minutes=5):
            return None
        return parsed.astimezone(timezone.utc)
    except (TypeError, ValueError):
        return None


def sha(data):
    if isinstance(data, str):
        data = data.encode()
    return hashlib.sha256(data).hexdigest()


def json_bytes(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()


def key_for_topic(topic: dict):
    fields = {k: str(topic.get(k, "")).strip() for k in ("topic", "main_category", "mid_category", "sub_category")}
    if not fields["topic"]:
        fields["topic"] = str(topic.get("title", "")).strip()
    return sha(json_bytes(fields))


def policy_fingerprint(*callables):
    """Track the qualification policy, not unrelated writer changes."""
    here = Path(__file__).parent
    pieces = [str(VERSION), os.getenv("OPENAI_REVIEW_MODEL", os.getenv("OPENAI_MODEL", "gpt-4.1-mini")).strip()]
    for filename in ("source_documents.py", "source_assessment.py", "source_evidence.py", "source_registry.py", "case_evidence.py", "cache_url.py", "passage_index.py", "source_qualification.py", "document_identity.py", "source_similarity.py", "text_integrity.py", "source_search_policy.py", "external_discovery.py", "official_sources.py", "case_reassessment.py", "case_specificity.py", "work_identity.py"):
        pieces.append(sha((here / filename).read_bytes()))
    pieces.extend(sha(inspect.getsource(fn)) for fn in callables)
    return sha(json_bytes(pieces))


def safe_label(value, default="unknown"):
    return value if isinstance(value, str) and SAFE_LABEL.fullmatch(value) else default


def safe_text(value, limit=500):
    return value if usable_text(value) and 0 < len(value) <= limit else ""


def identity_digest(doc):
    """Current publisher-supplied bibliographic identity, no raw metadata in cache."""
    meta = doc.get("document_metadata", {})
    doi = doc.get("doi_check", {})
    actual = (meta.get("citation_title", []) + doi.get("title", []) + meta.get("dc.title", [])
              + meta.get("og:title", []) + meta.get("pdf_title", []) + meta.get("page_title", []) + meta.get("identity_heading", []))
    # Without an identifiable source title, requalification is required.
    if not any(safe_text(x) for x in actual):
        return ""
    identity = {k: v for k, v in meta.items() if k in BIBLIOGRAPHY or k in {"application-name","html_language","original_encoding"}}
    return sha(json_bytes({"metadata": identity, "doi": {k: doi.get(k) for k in ("doi", "status", "title", "journal", "publisher")},
                           "identity_records":metadata_records(doc),"identity_heading":meta.get("identity_heading",[]),
                           "official_identity_evidence":meta.get("official_identity_evidence",{}),
                           "document_url": public_url(doc.get("document_url"))}))


def valid_anchor(doc, start, end, digest):
    text = doc.get("document_text", "")
    return (isinstance(text, str) and type(start) is int and type(end) is int
            and 0 <= start < end <= len(text) and 45 <= end-start <= 240 and isinstance(digest, str)
            and HEX.fullmatch(digest) is not None and GAP.strip() not in text[start:end]
            and sha(text[start:end]) == digest)


def cache_entry_result(doc, now, run_id, attempt):
    """Return a record and an explicit controlled rejection/eligibility reason."""
    url, url_reason = normalize_cache_url(doc.get("url"))
    final, final_reason = normalize_cache_url(doc.get("document_url"))
    if not url:
        return None, "source_" + url_reason
    if not final:
        return None, "final_" + final_reason
    identity = identity_digest(doc)
    text = doc.get("document_text")
    doi = doc.get("doi_check", {})
    start, end, anchor = doc.get("qualification_anchor_start"), doc.get("qualification_anchor_end"), doc.get("anchor_sha256")
    if not identity:
        return None, "missing_identity"
    if not isinstance(text, str) or sha(text) != doc.get("document_sha256"):
        return None, "document_digest_mismatch"
    if not valid_anchor(doc, start, end, anchor):
        return None, "invalid_anchor"
    if not proof_valid(doc.get("case_review_proof",{}),doc.get("kind"),doc.get("case_evidence",empty_case()),text,publisher_identity=doc.get("publisher_identity"),metadata=doc.get("document_metadata",{})):
        return None,"invalid_case_review_proof"
    if doc.get("kind") not in SOURCE_KINDS or not valid_case(doc.get("case_evidence", empty_case()), doc.get("kind")):
        return None, "invalid_kind_or_case"
    if not safe_text(doc.get("title")) or not safe_text(doc.get("publisher")):
        return None, "invalid_title_or_publisher"
    if doi.get("status") not in {"no_doi_found", "crossref_no_linked_adverse_update"}:
        return None, "invalid_doi_status"
    proof=doc.get("publisher_identity")
    if proof is None:
        # Compatibility for pre-qualified in-memory test/data adapters. Never
        # accept a publisher without independently verifiable metadata/body.
        proof,error=publisher_proof(doc)
        if not proof and not error and body_publisher_is_explicit(doc["publisher"],text):
            proof=make_record(doc["publisher"],"publisher","body_publisher_passage")
    if not verify_publisher_proof(doc,proof,doc["publisher"]):
        return None,"invalid_publisher_identity"
    entry = {"url": url, "document_url": final, "title": doc["title"], "publisher": doc["publisher"],"publisher_identity":proof,
            "kind": doc["kind"], "case_evidence": doc.get("case_evidence", empty_case()), "doi": doi.get("doi", ""), "doi_status": doi["status"],
            "document_sha256": doc["document_sha256"], "identity_sha256": identity,
            "anchor_sha256": anchor, "anchor_start": start, "anchor_end": end,
            "qualified_at": now.isoformat(), "qualified_run_id": run_id, "qualified_attempt": attempt,
            "selected": False,"case_review_proof":doc.get("case_review_proof",{}),
            "work_identity_keys":list(work_keys(doc)),"alternate_urls":public_aliases(doc)}
    if not validate_entry(entry, now):
        return None, "invalid_entry_metadata"
    return entry, "stored_" + ("normalized" if url_reason in {"tracking_removed","selector_and_tracking"}
                                or final_reason in {"tracking_removed","selector_and_tracking"}
                                else "public_selector" if "public_selector" in {url_reason,final_reason}
                                else "clean")


def make_entry(doc, now, run_id, attempt):
    return cache_entry_result(doc, now, run_id, attempt)[0]


def validate_entry(row, now, *, allow_expired=False):
    """Only allow exact metadata schema, bounded sizes, and recent records."""
    expected = {"url", "document_url", "title", "publisher", "kind", "doi", "doi_status", "document_sha256",
                "identity_sha256", "anchor_sha256", "anchor_start", "anchor_end", "qualified_at",
                "qualified_run_id", "qualified_attempt", "selected", "case_evidence", "publisher_identity", "case_review_proof"}
    if not isinstance(row, dict) or (set(row)!=expected and set(row)!=expected|{"work_identity_keys","alternate_urls"}):
        return False
    if "work_identity_keys" in row and (not valid_saved_keys(row) or not isinstance(row["alternate_urls"],list) or row["alternate_urls"]!=public_aliases(row)):
        return False
    at = timestamp(row["qualified_at"], now)
    doi = row["doi"]
    return (bool(at) and (allow_expired or now-at <= MAX_AGE) and public_url(row["url"]) == row["url"] and bool(row["url"])
            and public_url(row["document_url"]) == row["document_url"] and bool(row["document_url"])
            and bool(safe_text(row["title"])) and bool(safe_text(row["publisher"])) and row["kind"] in SOURCE_KINDS
            and valid_case(row["case_evidence"], row["kind"])
            and proof_valid(row["case_review_proof"],row["kind"],row["case_evidence"],publisher_identity=row["publisher_identity"])
            and valid_publisher_proof(row["publisher_identity"],row["publisher"])
            and isinstance(doi, str) and (doi == "" or re.fullmatch(r"10\.\d{4,9}/\S{1,200}", doi) is not None)
            and row["doi_status"] == ("crossref_no_linked_adverse_update" if doi else "no_doi_found")
            and all(isinstance(row[k], str) and HEX.fullmatch(row[k]) for k in ("document_sha256", "identity_sha256", "anchor_sha256"))
            and type(row["anchor_start"]) is int and type(row["anchor_end"]) is int
            and 0 <= row["anchor_start"] < row["anchor_end"] <= MAX_TEXT and 45 <= row["anchor_end"]-row["anchor_start"] <= 240
            and type(row["qualified_run_id"]) is int and row["qualified_run_id"] > 0
            and type(row["qualified_attempt"]) is int and row["qualified_attempt"] > 0
            and type(row["selected"]) is bool)


def reuse_entry(entry, fresh):
    """Restore prior classification only after an independent fresh retrieval."""
    doi = fresh.get("doi_check", {})
    if ("work_identity_keys" in entry and list(work_keys(fresh))!=entry["work_identity_keys"]
            or fresh.get("title") != entry["title"]
            or public_url(fresh.get("url")) != entry["url"] or public_url(fresh.get("document_url")) != entry["document_url"]
            or doi.get("status") != entry["doi_status"] or str(doi.get("doi", "")).casefold() != entry["doi"].casefold()
            or sha(fresh.get("document_text", "")) != entry["document_sha256"] or fresh.get("document_sha256") != entry["document_sha256"]
            or identity_digest(fresh) != entry["identity_sha256"]
            or not verify_publisher_proof(fresh,entry["publisher_identity"],entry["publisher"])
            or not valid_anchor(fresh, entry["anchor_start"], entry["anchor_end"], entry["anchor_sha256"])
            or not proof_valid(entry.get("case_review_proof",{}),entry["kind"],entry["case_evidence"],fresh.get("document_text",""),publisher_identity=entry["publisher_identity"],metadata=fresh.get("document_metadata",{}))):
        return None
    # New retrieval timestamp and actual current original remain attached.
    # Never reuse search text or ascribe facts to the cached classification.
    return {**fresh, "title": entry["title"], "publisher": entry["publisher"], "kind": entry["kind"], "case_evidence": entry["case_evidence"],
            "scope": "Previously qualified for this exact topic; original and identity freshly revalidated.",
            "publisher_identity":entry["publisher_identity"],"source_origins":source_origins(fresh),
            "anchor_sha256": entry["anchor_sha256"], "qualification_anchor_start": entry["anchor_start"],
            "qualification_anchor_end": entry["anchor_end"],"case_review_proof":entry.get("case_review_proof",{}),"alternate_urls":public_aliases(entry)}


def load_pair(directory: Path, now, *, require_receipt=True):
    """Restore only an exact bounded two-file pair and trusted downloader receipt."""
    try:
        paths = [directory / REGISTRY, directory / STATE]
        if any(p.is_symlink() or not p.is_file() or p.stat().st_size > MAX_FILE_BYTES for p in paths):
            return None
        raw, raw_state = (p.read_bytes() for p in paths)
        registry, state = json.loads(raw), json.loads(raw_state)
        if not isinstance(registry, dict) or not isinstance(state, dict):
            return None
        keys = ("schema_version", "report_date", "topic_key", "policy_sha256", "run_id", "run_attempt")
        if any(registry.get(k) != state.get(k) or registry.get(k) is None for k in keys):
            return None
        if registry["schema_version"] != VERSION or state.get("registry_sha256") != sha(raw):
            return None
        if require_receipt:
            receipt_path = directory / "trusted_artifact.json"
            if receipt_path.is_symlink() or receipt_path.stat().st_size > 4096:
                return None
            receipt = json.loads(receipt_path.read_bytes())
            if (receipt.get("run_id") != registry["run_id"] or receipt.get("run_attempt") != registry["run_attempt"]
                    or not HEX.fullmatch(receipt.get("archive_sha256", ""))
                    or receipt.get("registry_sha256") != sha(raw) or receipt.get("state_sha256") != sha(raw_state)):
                return None
        created = timestamp(state.get("updated_at"), now)
        if not created or now-created > MAX_AGE:
            return None
        entries = registry.get("entries")
        if not isinstance(entries, list) or len(entries) > MAX_ENTRIES:
            return None
        if not all(validate_entry(row, now, allow_expired=True) for row in entries):
            return None
        registry["entries"] = [row for row in entries if validate_entry(row, now)]
        return registry, state
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        return None


class SourceRecovery:
    def __init__(self, root: Path, report_date: str, topic: dict, policy: str, run_id: int, attempt: int, now=None, *, strict_cases=False):
        self.root, self.now = root, now or utcnow
        self.strict_cases=strict_cases
        self.context = {"schema_version": VERSION, "report_date": report_date, "topic_key": key_for_topic(topic),
                        "policy_sha256": policy, "run_id": run_id, "run_attempt": attempt}
        self.entries = {}
        self.attempts = {}
        self.registration = {}
        self.history = []
        self.sources_valid = set()
        self.direct_valid = set()
        self.case_current = {}
        self.selected_language_groups = {}
        self.phase = "source_pending"
        self.attempt_number = 0
        self.revalidation_count = 0
        self.reused_count = 0
        self.changed_count = 0
        self.unavailable_count = 0
        self.usage_by_attempt = {}
        self.previous_run_ids = []
        self.restore()
        self.restored_count = len(self.entries)
        self.persist()

    @classmethod
    def from_env(cls, today, topic, policy):
        raw = os.getenv("REPORT_SOURCE_RECOVERY_DIR")
        if not raw:
            return None
        try:
            root = Path(raw).resolve()
            temp = Path(os.environ["RUNNER_TEMP"]).resolve()
            if not root.is_relative_to(temp) or root == temp:
                raise ValueError("checkpoint outside runner temp")
            if os.getenv("GITHUB_REF") != "refs/heads/main" or os.getenv("GITHUB_EVENT_NAME") not in {"schedule", "workflow_dispatch"}:
                raise ValueError("checkpoint disabled for non-main or untrusted event")
            return cls(root, today, topic, policy, int(os.environ["GITHUB_RUN_ID"]), int(os.environ["GITHUB_RUN_ATTEMPT"]),strict_cases=True)
        except (OSError, ValueError, KeyError) as exc:
            print("Source cache initialization skipped: " + type(exc).__name__)
            return None

    def restore(self):
        inbox = self.root / "restore"
        pairs = []
        for folder in sorted(inbox.glob("run-*"))[:20]:
            if folder.is_symlink() or not folder.is_dir():
                continue
            pair = load_pair(folder, self.now())
            if not pair:
                continue
            registry, state = pair
            if any(registry.get(k) != self.context[k] for k in ("report_date", "topic_key", "policy_sha256")):
                continue
            # Newer complete snapshot wins, not a union which could resurrect removed entries.
            pairs.append((timestamp(state["updated_at"], self.now()), registry, state))
        if pairs:
            # Merge chronologically: explicit newer invalidations win, and a new
            # independent run that never saw an older registry cannot erase it.
            # All merged entries still require fresh original/identity/anchor validation.
            for _, registry, state in sorted(pairs, key=lambda p: (p[0], p[1]["run_id"], p[1]["run_attempt"])):
                previous = state.get("previous_run_ids", [])
                previous = [x for x in previous if type(x) is int and x > 0] if isinstance(previous, list) else []
                self.previous_run_ids = list(dict.fromkeys(self.previous_run_ids+previous+[registry["run_id"]]))[-20:]
                previous_attempts = state.get("attempted", [])
                if isinstance(previous_attempts, list):
                    for row in previous_attempts[-MAX_ATTEMPT_HISTORY:]:
                        if isinstance(row, dict):
                            url = public_url(row.get("url"))
                            digest = row.get("url_sha256")
                            policy = row.get("url_policy")
                            if row.get("status") not in STATUS or policy not in URL_REASONS:
                                continue
                            if url and url == row.get("url"):
                                key, identity = url, {"url": url}
                            elif isinstance(digest, str) and HEX.fullmatch(digest) and not row.get("url"):
                                key, identity = "sha256:" + digest, {"url_sha256": digest}
                            else:
                                continue
                            status = row["status"]
                            self.attempts[key] = {**identity, "url_policy": policy, "status": status,
                                "reason": safe_label(row.get("reason")), "route": safe_label(row.get("route"))}
                            if url and status in {"changed", "unavailable", "not_qualified"}:
                                self.entries.pop(url, None)
                # An entry explicitly qualified in this snapshot supersedes its earlier invalidation.
                self.entries.update({row["url"]: row for row in registry["entries"]})
                prior = state.get("usage_by_attempt", {})
                if isinstance(prior, dict):
                    for attempt_key, counters in list(prior.items())[-30:]:
                        if (isinstance(attempt_key, str) and re.fullmatch(r"\d+:\d+", attempt_key)
                                and isinstance(counters, dict)):
                            cleaned = {k: counters[k] for k in ("input_tokens", "output_tokens", "total_tokens", "requests")
                                       if type(counters.get(k)) is int and 0 <= counters[k] <= 100_000_000}
                            if len(cleaned) == 4:
                                cleaned["complete_response_usage"] = counters.get("complete_response_usage") is True
                                self.usage_by_attempt[attempt_key] = cleaned
            self.attempts = dict(list(self.attempts.items())[-MAX_ATTEMPT_HISTORY:])
            self.usage_by_attempt = dict(list(self.usage_by_attempt.items())[-30:])
        print("Source cache restore: " + json.dumps({"matched": bool(pairs), "stored_qualified": len(self.entries),
                                                     "prior_runs": len(self.previous_run_ids)}))

    def metrics(self):
        return {"restored_candidates": self.restored_count, "revalidated": self.revalidation_count,
                "reused": self.reused_count, "changed": self.changed_count, "unavailable": self.unavailable_count,
                "qualified_current": len(self.sources_valid),
                "qualified_original_language_groups": language_counts(self.case_current.values()),
                "selected_original_language_groups": self.selected_language_groups,
                "direct_case_current": sum(d.get("case_evidence", {}).get("role") == "firsthand" for d in self.case_current.values()),
                "secondary_case_current": sum(d.get("case_evidence", {}).get("role") == "secondary" for d in self.case_current.values()),
                "case_grade": ("A" if len(self.direct_valid)==1 else "B") if self.direct_valid else "",
                "hosted_search_rounds": sum(row["route"] == "hosted_search" for row in self.history),
                "stored_qualified": len(self.entries), "case_ready": bool(self.direct_valid),
                "cache_registration": dict(Counter(self.registration.values())),
                "url_policy_counts": dict(Counter(row["url_policy"] for row in self.attempts.values())),
                "attempted_with_public_url": sum("url" in row for row in self.attempts.values()),
                "attempted_hash_only": sum("url_sha256" in row for row in self.attempts.values())}

    def concrete_case_record(self,doc):
        return proof_valid(doc.get("case_review_proof",{}),doc.get("kind"),doc.get("case_evidence",{}),
                           doc.get("document_text"),require_specific=self.strict_cases,publisher_identity=doc.get("publisher_identity"),
                           metadata=doc.get("document_metadata") if doc.get("document_text") is not None else None)

    def candidates(self):
        # Retain all qualified candidates, but revalidate selected originals and direct candidates first.
        rows = [row for row in self.entries.values() if validate_entry(row, self.now()) and self.concrete_case_record(row)]
        return sorted(rows, key=lambda r: (not r["selected"], r["case_evidence"]["role"] == "context", r["url"]))[:12]

    def record_attempt(self, url, status, reason="", route=""):
        if status not in STATUS:
            return
        safe, policy = normalize_cache_url(url)
        key = attempt_key(url)
        identity = {"url": safe} if safe else {"url_sha256": key.removeprefix("sha256:")}
        # Keep the fact that a tracking URL was normalized when a later event uses its clean form.
        previous = self.attempts.get(key, {})
        if policy in {"clean", "public_selector"} and previous.get("url_policy") in {"tracking_removed","selector_and_tracking"}:
            policy = previous["url_policy"]
        self.attempts[key] = {**identity, "url_policy": policy, "status": status,
                              "reason": safe_label(reason), "route": safe_label(route)}
        if len(self.attempts) > MAX_ATTEMPT_HISTORY:
            del self.attempts[next(iter(self.attempts))]

    def search_history(self):
        # Never send hash-only diagnostics or secret-bearing URLs to the model.
        return [row for row in self.attempts.values() if "url" in row][-24:]

    def record_route(self, route, round_index, candidates):
        self.history.append({"route": safe_label(route), "round": round_index, "candidate_count": candidates})
        self.persist()

    def record_qualified(self, docs):
        for doc in docs:
            if not self.concrete_case_record(doc):
                self.registration[attempt_key(doc.get("url"))]="case_specificity_unverified"
                continue
            entry, reason = cache_entry_result(doc, self.now(), self.context["run_id"], self.context["run_attempt"])
            self.registration[attempt_key(doc.get("url"))] = reason
            same=next((prior for key,prior in self.case_current.items() if key!=doc["url"] and same_work(prior,doc)),None)
            if same is not None:
                self.registration[attempt_key(doc.get("url"))]="duplicate_work_identity"
                prior_entry=self.entries.get(public_url(same["url"]))
                if prior_entry:
                    prior_entry["alternate_urls"]=public_aliases(prior_entry,[doc.get("url"),doc.get("document_url"),*doc.get("alternate_urls",[])])
                    prior_entry.setdefault("work_identity_keys",list(entry_keys(prior_entry)))
                self.record_attempt(doc["url"],"duplicate_alias","duplicate_work_identity","source_assessment")
                continue
            self.sources_valid.add(doc["url"])
            self.case_current[doc["url"]] = doc
            self.direct_valid = {d["url"] for d in qualified_case(list(self.case_current.values()))}
            self.record_attempt(doc["url"], "qualified", route="source_assessment")
            if entry:
                other=next((e for u,e in self.entries.items() if u!=entry["url"] and same_entry(e,entry)),None)
                if other is not None:
                    entry["alternate_urls"]=public_aliases(entry,[other["url"],other["document_url"],*other.get("alternate_urls",[])])
                    self.entries.pop(other["url"],None)
                self.entries[entry["url"]] = entry
        self.persist()
        if docs:
            print("Source cache registration: " + json.dumps({
                "outcomes": dict(Counter(self.registration.values())), "stored_qualified": len(self.entries),
                "url_policy_counts": self.metrics()["url_policy_counts"]}, ensure_ascii=False))

    def revalidated(self, entry, fresh):
        self.revalidation_count += 1
        url = entry["url"]
        restored = reuse_entry(entry, fresh) if fresh else None
        if restored and not self.concrete_case_record(restored):restored=None
        if restored:
            self.reused_count += 1
            self.sources_valid.add(url)
            self.case_current[url] = restored
            self.direct_valid = {d["url"] for d in qualified_case(list(self.case_current.values()))}
            self.record_attempt(url, "reused", route="cache")
            return restored
        # Invalidate the old classification; if content changed, send fresh document
        # to the normal qualification gate, not straight to writing.
        self.entries.pop(url, None)
        self.sources_valid.discard(url)
        self.case_current.pop(url, None)
        self.direct_valid = {d["url"] for d in qualified_case(list(self.case_current.values()))}
        self.changed_count += int(fresh is not None)
        self.unavailable_count += int(fresh is None)
        self.record_attempt(url, "changed" if fresh else "unavailable", route="cache")
        return None

    def sync_qualified(self, qualified):
        qualified=unique_documents(qualified)
        self.sources_valid = {d["url"] for d in qualified}
        self.case_current = {d["url"]: d for d in qualified}
        self.direct_valid = {d["url"] for d in qualified_case(qualified)}

    def select(self, selected):
        # selected is the actual final set, not merely the previously stored set.
        urls = {public_url(d["url"]) for d in selected}
        for entry in self.entries.values():
            entry["selected"] = entry["url"] in urls
        self.selected_language_groups = language_counts(selected)
        self.phase = "source_ready"
        self.persist()

    def set_phase(self, phase, attempt_number=None):
        if phase not in PHASES:
            raise ValueError("bad recovery phase")
        self.phase = phase
        if attempt_number is not None:
            self.attempt_number = attempt_number
        self.persist()

    def finish(self, *, error=None, usage=None):
        failed_stage = self.phase if error else ""
        if error:
            self.phase = "failed"
        self.persist(failed_stage=failed_stage, error_type=type(error).__name__ if error else "",
                     error_code=safe_label(getattr(error, "code", "")) if error else "", usage=usage)

    def persist(self, *, failed_stage="", error_type="", error_code="", usage=None):
        """Atomic individual files + linked digest; mismatched pair rejected next run."""
        now = self.now()
        entries = [e for e in self.entries.values() if validate_entry(e, now)]
        entries.sort(key=lambda e: (not e["selected"], e["case_evidence"]["role"] == "context", e["url"]))
        deduped=[]
        for e in entries:
            prior=next((p for p in deduped if same_entry(p,e)),None)
            if prior is not None:
                prior["alternate_urls"]=public_aliases(prior,[e["url"],e["document_url"],*e.get("alternate_urls",[])])
                prior.setdefault("work_identity_keys",list(entry_keys(prior)))
                continue
            deduped.append(e)
        entries = deduped[:MAX_ENTRIES]
        self.entries = {e["url"]: e for e in entries}
        registry = {**self.context, "entries": entries}
        output = self.root / "upload"
        try:
            save_json_atomic(output / REGISTRY, registry)
            registry_bytes = (output / REGISTRY).read_bytes()
            current = {k: usage.get(k, 0) for k in ("input_tokens","output_tokens","total_tokens","requests")} if usage is not None else {}
            if usage is not None:
                current["complete_response_usage"] = usage.get("complete_response_usage") is True
                attempt_key = f"{self.context['run_id']}:{self.context['run_attempt']}"
                self.usage_by_attempt[attempt_key] = current
            usage_by_attempt = dict(list(self.usage_by_attempt.items())[-30:])
            cumulative = {k: sum(v.get(k, 0) for v in usage_by_attempt.values())
                          for k in ("input_tokens","output_tokens","total_tokens","requests")}
            state = {**self.context, "updated_at": now.isoformat(), "registry_sha256": sha(registry_bytes),
                     "phase": self.phase, "failed_stage": failed_stage, "error_type": safe_label(error_type),
                     "error_code": safe_label(error_code), "attempt_number": self.attempt_number,
                     "missing_sources": max(0, 6-len(self.sources_valid)), "missing_direct": not bool(self.direct_valid),
                     "missing_case": not bool(self.direct_valid),
                     "attempted": list(self.attempts.values())[-MAX_ATTEMPT_HISTORY:], "search_routes": self.history[-8:],
                     "previous_run_ids": self.previous_run_ids, "current_usage": current, "cumulative_usage": cumulative,
                     "usage_by_attempt": usage_by_attempt,
                     "usage_note": "Recorded API responses from restored checkpoints only; older or unavailable attempts may be missing.",
                     "cache": self.metrics()}
            save_json_atomic(output / STATE, state)
            if (output/REGISTRY).stat().st_size > MAX_FILE_BYTES or (output/STATE).stat().st_size > MAX_FILE_BYTES:
                raise OSError("checkpoint too large")
        except (OSError, ValueError) as exc:
            # Checkpoint failure must not accept unverified evidence or block valid fresh generation.
            print("Source cache checkpoint failed: " + type(exc).__name__)
            for name in FILES:
                try:
                    (output/name).unlink(missing_ok=True)
                except OSError:
                    pass
