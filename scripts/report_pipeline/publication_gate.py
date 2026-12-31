"""Fail closed for new/changed report bundles before staging or public promotion."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import re
import subprocess

from .claim_evidence import ALL_KEYS, KINDS, collect_units, needs_anchor, verify_claim_coverage
from .source_evidence import EvidenceError, validate_source_bindings
from .source_documents import DIRECT_SOURCE_KINDS, SOURCE_KINDS
from .case_evidence import has_case, valid_case
from .case_reassessment import proof_valid
from .document_identity import valid_publisher_proof, valid_record
from .work_identity import work_keys,same_work

METHOD = "web_search_direct_document_claim_review_v2"
METHOD_FINAL_QUALITY = "web_search_direct_document_claim_review_v2_final_quality_v5"
DIGEST = re.compile(r"^[0-9a-f]{64}$")
ARTIFACT = re.compile(r"^outputs/([^/]+)_(?:Report\.(?:json|html|pdf)|Evidence\.json)$")


def file_sha256(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()



def verify_index_anchor(anchor: dict, source_key: str) -> None:
    """Validate new audit IDs/offsets against their recorded passage digest.
    Original text is intentionally not published; the generator performs the
    exact original-slice comparison before storing this record.
    """
    start, end = anchor.get("start"), anchor.get("end")
    digest = anchor.get("passage_sha256", "")
    if (type(start) is not int or type(end) is not int or start < 0
            or not 45 <= end-start <= 240 or not DIGEST.fullmatch(digest)
            or anchor.get("passage_id") != f"{source_key}.{start}.{digest[:10]}"):
        raise EvidenceError("invalid indexed passage evidence record")


def verify_indexed_source_coverage(report: dict, sources: list[dict]) -> None:
    from .source_observation import case_omitted
    covered = set()
    expected = {(section["id"], key) for section in report["sections"]
                for key in section.get("source_keys", [])}
    expected |= {("quotation", f"source_{i}") for i, source in enumerate(sources, 1)
                 if source["url"] == report.get("quotation", {}).get("source_url")}
    for i, source in enumerate(sources, 1):
        key = f"source_{i}"
        for anchor in source["review_anchors"]:
            verify_index_anchor(anchor, key)
            covered.add((anchor["field"], key))
    if (covered != expected or any(not section.get("source_keys") and not case_omitted(report,section) for section in report["sections"])
            or not any(field == "quotation" for field, _ in covered)):
        raise EvidenceError("indexed section evidence coverage mismatch")

def verify_source_work_identity(sources,work_version=None):
    """Verify fresh manifests without retroactively rewriting old editions."""
    if work_version is not None and (type(work_version) is not int or work_version!=1):
        raise EvidenceError("unknown source work identity policy")
    if work_version==1 or any("work_identity_keys" in s for s in sources):
        if any(s.get("work_identity_keys")!=list(work_keys(s)) for s in sources):
            raise EvidenceError("unverified source work identity")
        if any(same_work(a,b) for i,a in enumerate(sources) for b in sources[i+1:]):
            raise EvidenceError("duplicate original work in source manifest")


def verify_bundle(prefix: Path, *, require_case_policy=False, require_identity_policy=False, require_specific_case=False, require_work_policy=False) -> None:
    paths = [prefix.with_name(prefix.name + "_Report." + ext) for ext in ("json", "html", "pdf")]
    evidence_path = prefix.with_name(prefix.name + "_Evidence.json")
    try:
        manifest = json.loads(evidence_path.read_text(encoding="utf-8"))
        report = json.loads(paths[0].read_text(encoding="utf-8"))
        if manifest["method"] not in {METHOD,METHOD_FINAL_QUALITY} or manifest["review"] != "passed":
            raise EvidenceError("missing current claim verification")
        if manifest["artifact_sha256"] != {path.name: file_sha256(path) for path in paths}:
            raise EvidenceError("report JSON/HTML/PDF hash mismatch")
        sources = manifest["sources"]
        from .source_observation import is_observed_report, validate_summary, NOTICE, CASE_NOTICE,CASE_OMITTED_NOTICE,case_omitted
        observation=manifest.get("source_quality")
        observed=is_observed_report(report)
        if observed != (observation is not None) or ("source_quality" in report and not observed):
            raise EvidenceError("observation policy mode mismatch")
        if observed:
            if manifest["method"]!=METHOD_FINAL_QUALITY or any(manifest.get(k)!=v for k,v in {"case_evidence_version":3,"source_identity_version":1,"identity_evidence_version":1,"passage_index_version":1,"claim_verdict_version":2}.items()):
                raise EvidenceError("observation requires current fact and integrity audit policies")
            case_keys=next((s.get("source_keys",[]) for s in report["sections"] if s.get("id")=="04"),[])
            case_sources=[s for i,s in enumerate(sources,1) if f"source_{i}" in case_keys and any(a.get("field")=="04" for a in s.get("review_anchors",[]))]
            validate_summary(report,observation,sources,has_case(case_sources))
        validate_source_bindings(report, sources, allow_partial=observed)
        if require_work_policy and manifest.get("source_identity_version")!=1:
            raise EvidenceError("missing current source work identity policy")
        verify_source_work_identity(sources,manifest.get("source_identity_version"))
        if any(not DIGEST.fullmatch(source.get("document_sha256", "")) or
               not source.get("retrieved_at") or (not observed and not source.get("review_anchors")) or source.get("kind") not in SOURCE_KINDS
               or source.get("doi_check", {}).get("status") not in {
                   "no_doi_found", "crossref_no_linked_adverse_update"} for source in sources):
            raise EvidenceError("incomplete original-source evidence")
        if any(not proof_valid(s.get("case_review_proof",{}),s["kind"],s.get("case_evidence",{}),allow_deselected=True) for s in sources):
            raise EvidenceError("invalid independent case reassessment proof")
        identity_version=manifest.get("identity_evidence_version")
        if identity_version is not None or require_identity_policy:
            if type(identity_version) is not int or identity_version != 1:
                raise EvidenceError("missing current publisher identity policy")
            for source in sources:
                if not valid_publisher_proof(source.get("publisher_identity"),source.get("publisher")):
                    raise EvidenceError("invalid publisher identity record")
                origins=source.get("source_origins")
                if not isinstance(origins,list) or len(origins)>6 or not all(valid_record(r) and r["role"] in {"cited_origin","article_origin"} for r in origins):
                    raise EvidenceError("invalid original source attribution records")
        if any(section.get("id") == "04" for section in report.get("sections", [])):
            case = next(section for section in report["sections"] if section.get("id") == "04")
            case_sources = [source for i, source in enumerate(sources, 1)
                            if f"source_{i}" in case.get("source_keys", [])
                            and any(anchor.get("field") == "04" for anchor in source["review_anchors"])]
            version = manifest.get("case_evidence_version")
            if require_specific_case and version not in {2,3}:
                raise EvidenceError("missing current concrete case evidence policy")
            if version in {1,2,3} and type(version) is int:
                if version==2 and any(s.get("case_review_proof",{}).get("version")==3 for s in sources):
                    raise EvidenceError("new descriptive proof requires case evidence policy v3")
                if version>=2 and any(not proof_valid(s.get("case_review_proof",{}),s["kind"],s.get("case_evidence",{}),allow_deselected=True,require_specific=True,publisher_identity=s.get("publisher_identity"),metadata=s.get("bibliographic_metadata",{})) for s in sources):
                    raise EvidenceError("case requires concrete original-specific proof")
                if not all(valid_case(s.get("case_evidence"), s["kind"]) for s in sources) or (not observed and not has_case(case_sources)):
                    raise EvidenceError("case study lacks qualified same-case original or independent corroboration")
            elif require_case_policy or version is not None:
                raise EvidenceError("missing current case evidence policy")
            elif not any(s["kind"] in DIRECT_SOURCE_KINDS for s in case_sources):
                raise EvidenceError("case study has no direct original-source review anchor")
        index_version = manifest.get("passage_index_version")
        if index_version is not None:
            if type(index_version) is not int or index_version != 1:
                raise EvidenceError("unknown passage index version")
            verify_indexed_source_coverage(report, sources)
        audit = manifest["claims"]
        verify_claim_coverage(report, audit)
        if manifest["method"]==METHOD_FINAL_QUALITY or "final_quality_audit" in manifest:
            from .final_quality import verify_quality_manifest
            verify_quality_manifest(report,audit,manifest.get("final_quality_audit"))
        units = {unit["id"]: unit for unit in collect_units(report)}
        for item in audit:
            unit = units[item["id"]]
            if item["kind"] not in KINDS:
                raise EvidenceError("unknown claim classification")
            verdict_version=manifest.get("claim_verdict_version")
            if verdict_version is not None:
                if type(verdict_version) is not int or verdict_version!=2:
                    raise EvidenceError("unknown claim verdict version")
                from .claim_review_contract import validate_audit_v2
                validate_audit_v2(unit,item)
            if unit.get("source_usage_reference") and (index_version != 1 or verdict_version != 2):
                raise EvidenceError("source usage reference requires indexed independent review")
            if (needs_anchor(unit, item["kind"]) or
                    (unit["group"].startswith(("reading.", "source.", "quotation"))
                     and not unit.get("source_usage_reference"))) and not item["anchors"]:
                raise EvidenceError("unanchored claim")
            for anchor in item["anchors"]:
                if (anchor["source_key"] not in ALL_KEYS or anchor["source_key"] not in unit["source_keys"]
                        or not DIGEST.fullmatch(anchor["passage_sha256"])
                        or not DIGEST.fullmatch(anchor["assertion_sha256"])):
                    raise EvidenceError("invalid claim evidence record")
                if index_version == 1:
                    verify_index_anchor(anchor, anchor["source_key"])
        html = paths[1].read_text(encoding="utf-8")
        if observed:
            if observation["result"]=="PASS_WITH_WARNINGS" and NOTICE not in html:
                raise EvidenceError("missing public source quality warning")
            if not has_case(case_sources) and (CASE_OMITTED_NOTICE if case_omitted(report) else CASE_NOTICE) not in html:
                raise EvidenceError("missing public case limitation")
        for numbers in report["claim_citations"].values():
            for number in numbers:
                if f'href="#source-{number}"' not in html or f'id="source-{number}"' not in html:
                    raise EvidenceError("missing rendered citation link")
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        raise EvidenceError(f"{prefix.name}: {exc}") from exc


def verify_changed_reports(root: Path, diff_args: list[str]) -> int:
    paths = subprocess.check_output(
        ["git", "diff", "--name-only", "-z", *diff_args, "--", "outputs/", "public/reports.json", "public/latest.json"],
        cwd=root, text=True,
    ).split("\0")
    prefixes = {match.group(1) for path in paths if (match := ARTIFACT.fullmatch(path))}
    for name in sorted(prefixes):
        verify_bundle(root / "outputs" / name, require_case_policy=True, require_identity_policy=True, require_specific_case=True, require_work_policy=True)
    if prefixes or "public/latest.json" in paths or "public/reports.json" in paths:
        catalog = json.loads((root / "public/reports.json").read_text(encoding="utf-8"))
        latest = json.loads((root / "public/latest.json").read_text(encoding="utf-8"))
        if latest not in catalog:
            raise EvidenceError("latest pointer is inconsistent with catalog")
        for name in prefixes:
            report = json.loads((root / "outputs" / (name + "_Report.json")).read_text(encoding="utf-8"))
            items = [row for row in catalog if row.get("html_path") == f"outputs/{name}_Report.html"]
            if (len(items) != 1 or items[0].get("pdf_path") != f"outputs/{name}_Report.pdf"
                    or items[0].get("title") != report.get("title") or items[0].get("date") != report.get("date")):
                raise EvidenceError(f"{name}: catalog does not match verified bundle")
    return len(prefixes)
