"""Rules for the GitHub workflows that actionlint doesn't know about (THREAT_MODEL E3 and T3).

tests/test_check_workflows.py runs these over .github/workflows, so breaking one fails CI.
"""

import re
from pathlib import Path
from typing import Any

import yaml

PINNED = re.compile(r"^[\w.-]+/[\w./-]+@[0-9a-f]{40}$")
PINNED_IMAGE = re.compile(r"^docker://\S+@sha256:[0-9a-f]{64}$")


def load(path: Path) -> dict[Any, Any]:
    workflow = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(workflow, dict):
        raise ValueError(f"{path} isn't a workflow")
    return workflow


def triggers(workflow: dict[Any, Any]) -> set[str]:
    # YAML 1.1 reads a bare `on` key as the boolean True.
    on = workflow.get("on", workflow.get(True))
    if isinstance(on, str):
        return {on}
    if isinstance(on, list | dict):
        return {str(t) for t in on}
    return set()


def problems(workflow: dict[Any, Any]) -> list[str]:
    found = []

    # Runs with the base repository's secrets and a write token, on code a fork can influence.
    if "pull_request_target" in triggers(workflow):
        found.append("pull_request_target trigger")

    # Without a top-level block, every job gets the repository's default token, which can be read-write.
    top = workflow.get("permissions")
    if not isinstance(top, dict):
        found.append("top-level permissions must be a map, e.g. {contents: read}")
    elif any(level != "read" for level in top.values()):
        found.append("top-level permissions must be read-only; ask for more in the job that needs it")

    for name, job in (workflow.get("jobs") or {}).items():
        permissions = job.get("permissions")
        if permissions == "write-all":
            found.append(f"{name}: write-all")
        # An OIDC token is AWS credentials here; the environment is what puts a reviewer in front of them.
        if isinstance(permissions, dict) and permissions.get("id-token") == "write" and not job.get("environment"):
            found.append(f"{name}: id-token: write without an environment")

        # A tag can be moved to other code after review; a commit SHA can't.
        uses = [job["uses"]] if "uses" in job else [step["uses"] for step in job.get("steps", []) if "uses" in step]
        for ref in uses:
            if not (ref.startswith("./") or PINNED.match(ref) or PINNED_IMAGE.match(ref)):
                found.append(f"{name}: {ref} isn't pinned to a commit SHA")

    return found
