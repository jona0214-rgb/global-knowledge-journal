"""Download only metadata checkpoint artifacts produced by trusted Daily main runs.

Uses the workflow-scoped, actions:read GITHUB_TOKEN only for api.github.com.
Never forwards it to an artifact storage redirect. Failure => fresh research.
"""
from __future__ import annotations

import io
import json
import os
from pathlib import Path
import re
import stat
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener
import zipfile

from report_pipeline.source_registry import FILES, MAX_FILE_BYTES, REGISTRY, STATE, sha
from report_pipeline.json_store import save_json_atomic

API = "https://api.github.com"
WORKFLOW_PATH = ".github/workflows/daily-report.yml"
ARTIFACT_NAME = re.compile(r"^journal-source-state-(\d+)-(\d+)$")
MAX_ARCHIVE = 1024*1024
MAX_RUNS = 20
MAX_ARTIFACTS = 8


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def allowed_storage(url):
    p = urlsplit(url)
    host = p.hostname or ""
    return (p.scheme == "https" and p.port in (None, 443) and not p.username and not p.password
            and (host.endswith(".blob.core.windows.net") or host.endswith(".actions.githubusercontent.com")
                 or host.endswith(".githubusercontent.com")))


class GitHubArtifacts:
    def __init__(self, repo: str, token: str):
        if not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", repo) or not token:
            raise ValueError("invalid repository or token")
        self.base = API + "/repos/" + repo
        self.token = token
        self.opener = build_opener(NoRedirect())

    def request(self, path):
        if not path.startswith("/actions/"):
            raise ValueError("invalid API path")
        return self.opener.open(Request(self.base + path, headers={
            "Authorization": "Bearer "+self.token, "Accept": "application/vnd.github+json",
            "User-Agent": "GlobalKnowledgeJournal-SourceCheckpoint",
        }), timeout=12)

    def get(self, path):
        with self.request(path) as response:
            data = response.read(2*1024*1024+1)
            if len(data) > 2*1024*1024:
                raise ValueError("API data exceeds limit")
            return json.loads(data)

    def download(self, artifact_id):
        if type(artifact_id) is not int or artifact_id <= 0:
            raise ValueError("invalid artifact id")
        try:
            with self.request(f"/actions/artifacts/{artifact_id}/zip") as response:
                data = response.read(MAX_ARCHIVE+1)
        except HTTPError as exc:
            redirect = exc.headers.get("Location", "")
            if exc.code not in (301, 302, 303, 307, 308) or not allowed_storage(redirect):
                raise ValueError("untrusted artifact storage") from None
            # No auth header on the storage request (short-lived signed URL).
            with self.opener.open(Request(redirect, headers={"User-Agent": "GlobalKnowledgeJournal-SourceCheckpoint"}), timeout=12) as response:
                data = response.read(MAX_ARCHIVE+1)
        if len(data) > MAX_ARCHIVE:
            raise ValueError("archive exceeds limit")
        return data


def trusted_run(run, repo, workflow_id, current_id):
    """Only this repository's main schedule/manual workflow; never PR or forks."""
    if not isinstance(run, dict):
        return False
    original_repo, head_repo = run.get("repository"), run.get("head_repository")
    if not isinstance(original_repo, dict) or not isinstance(head_repo, dict):
        return False
    return (type(run.get("id")) is int and run["id"] > 0
            and run.get("workflow_id") == workflow_id and run.get("head_branch") == "main"
            and run.get("event") in {"schedule", "workflow_dispatch"}
            and str(original_repo.get("full_name", "")).casefold() == repo.casefold()
            and str(head_repo.get("full_name", "")).casefold() == repo.casefold()
            and (run.get("status") == "completed" or run["id"] == current_id)
            and type(run.get("run_attempt")) is int and run["run_attempt"] > 0)


def artifact_candidate(artifact, run, current_id, current_attempt):
    raw_name = artifact.get("name") if isinstance(artifact, dict) else None
    name = ARTIFACT_NAME.fullmatch(raw_name) if isinstance(raw_name, str) else None
    if not name or int(name[1]) != run["id"]:
        return None
    attempt = int(name[2])
    if attempt < 1 or attempt > run["run_attempt"] or (run["id"] == current_id and attempt >= current_attempt):
        return None
    parent = artifact.get("workflow_run") or {}
    if parent and (not isinstance(parent, dict) or parent.get("id") != run["id"] or parent.get("head_branch") != "main"):
        return None
    size = artifact.get("size_in_bytes")
    digest = artifact.get("digest", "")
    if (artifact.get("expired") is not False or type(size) is not int or not 0 < size <= MAX_ARCHIVE
            or not isinstance(digest, str) or not re.fullmatch(r"sha256:[0-9a-f]{64}", digest)
            or type(artifact.get("id")) is not int):
        return None
    return attempt, digest[7:]


def restore_archive(data, digest, target, run_id, attempt):
    """Do not extract paths from ZIP; exact allowlist, no links, bounded uncompressed size."""
    if len(data) > MAX_ARCHIVE or sha(data) != digest:
        raise ValueError("artifact digest mismatch")
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        info = archive.infolist()
        if len(info) != 2 or {i.filename for i in info} != FILES:
            raise ValueError("invalid checkpoint archive members")
        values = {}
        for item in info:
            if (item.is_dir() or stat.S_ISLNK(item.external_attr >> 16)
                    or item.file_size > MAX_FILE_BYTES or item.file_size < 1):
                raise ValueError("invalid checkpoint archive member")
            values[item.filename] = archive.read(item)
    # Reject malformed or mismatched pair before writing.
    registry, state = json.loads(values[REGISTRY]), json.loads(values[STATE])
    if (not isinstance(registry, dict) or not isinstance(state, dict)
            or registry.get("run_id") != run_id or registry.get("run_attempt") != attempt
            or state.get("run_id") != run_id or state.get("run_attempt") != attempt
            or state.get("registry_sha256") != sha(values[REGISTRY])):
        raise ValueError("checkpoint provenance or registry digest mismatch")
    target.mkdir(parents=True, exist_ok=False)
    for name, value in values.items():
        (target/name).write_bytes(value)
    save_json_atomic(target/"trusted_artifact.json", {"run_id": run_id, "run_attempt": attempt,
        "archive_sha256": digest, "registry_sha256": sha(values[REGISTRY]), "state_sha256": sha(values[STATE])})


def restore_checkpoints(client, repo, current_id, current_attempt, root):
    workflow = client.get("/actions/workflows/daily-report.yml")
    workflow_id = workflow.get("id")
    if type(workflow_id) is not int or workflow.get("path") != WORKFLOW_PATH:
        raise ValueError("workflow identity mismatch")
    result = client.get(f"/actions/workflows/{workflow_id}/runs?branch=main&per_page={MAX_RUNS}")
    runs = result.get("workflow_runs", [])
    if not isinstance(runs, list):
        raise ValueError("bad workflow run list")
    runs = runs[:MAX_RUNS]
    if not any(isinstance(r, dict) and r.get("id") == current_id for r in runs):
        runs.insert(0, client.get(f"/actions/runs/{current_id}"))
    root.mkdir(parents=True, exist_ok=True)
    restored = 0
    for run in runs:
        if restored >= MAX_ARTIFACTS:
            break
        if not trusted_run(run, repo, workflow_id, current_id):
            continue
        try:
            artifacts = client.get(f"/actions/runs/{run['id']}/artifacts?per_page=100").get("artifacts", [])
        except (OSError, ValueError, TypeError):
            continue
        candidates = []
        for art in artifacts if isinstance(artifacts, list) else []:
            candidate = artifact_candidate(art, run, current_id, current_attempt)
            if candidate:
                candidates.append((candidate[0], candidate[1], art))
        # Latest attempt for each run first; previous missing/corrupt snapshots may fall back.
        # Before topic selection we do not know which attempt's effective date/topic
        # will match. Keep up to two attempts per run under the total cap.
        for attempt, digest, art in sorted(candidates, key=lambda row: row[0], reverse=True)[:2]:
            if restored >= MAX_ARTIFACTS:
                break
            target = root / f"run-{run['id']}-{attempt}"
            try:
                restore_archive(client.download(art["id"]), digest, target, run["id"], attempt)
                restored += 1
            except (OSError, ValueError, TypeError, KeyError, RuntimeError, zipfile.BadZipFile) as exc:
                print("Source checkpoint ignored: " + type(exc).__name__)
    print("Source checkpoint download: " + json.dumps({"restored_runs": restored}))
    return restored


def main():
    try:
        root = Path(os.environ["REPORT_SOURCE_RECOVERY_DIR"]).resolve()
        temp = Path(os.environ["RUNNER_TEMP"]).resolve()
        repo = os.environ["GITHUB_REPOSITORY"]
        if root == temp or not root.is_relative_to(temp) or os.environ.get("GITHUB_REF") != "refs/heads/main":
            raise ValueError("not trusted main runner directory")
        if os.environ.get("GITHUB_EVENT_NAME") not in {"schedule", "workflow_dispatch"}:
            raise ValueError("not a trusted trigger")
        client = GitHubArtifacts(repo, os.environ["GH_TOKEN"])
        restore_checkpoints(client, repo, int(os.environ["GITHUB_RUN_ID"]), int(os.environ["GITHUB_RUN_ATTEMPT"]), root/"restore")
    except (OSError, ValueError, TypeError, KeyError, AttributeError, zipfile.BadZipFile) as exc:
        # No token, signed URL or external response text in logs.
        print("Source checkpoint unavailable; fresh research: " + type(exc).__name__)


if __name__ == "__main__":
    main()
