from pathlib import Path
from typing import Any

import pytest

from scripts.check_workflows import load, problems, triggers

WORKFLOWS = sorted((Path(__file__).parent.parent / ".github" / "workflows").glob("*.yml"))
SHA = "3d3c42e5aac5ba805825da76410c181273ba90b1"


def workflow(overrides: dict[Any, Any] | None = None) -> dict[Any, Any]:
    base: dict[Any, Any] = {
        True: {"push": {"branches": ["main"]}},
        "permissions": {"contents": "read"},
        "jobs": {"test": {"runs-on": "ubuntu-24.04", "steps": [{"uses": f"actions/checkout@{SHA}"}]}},
    }
    return base | (overrides or {})


def test_the_repos_workflows_are_found() -> None:
    assert [p.name for p in WORKFLOWS] == ["ci.yml", "deploy.yml"]


@pytest.mark.parametrize("path", WORKFLOWS, ids=lambda p: p.name)
def test_the_repos_workflows_follow_the_rules(path: Path) -> None:
    assert problems(load(path)) == []


def test_the_deploy_workflow_is_manual_only() -> None:
    assert triggers(load(WORKFLOWS[1])) == {"workflow_dispatch"}


def test_a_clean_workflow_passes() -> None:
    assert problems(workflow()) == []


@pytest.mark.parametrize("on", ["pull_request_target", ["push", "pull_request_target"], {"pull_request_target": None}])
def test_pull_request_target_is_refused_in_every_form(on: object) -> None:
    assert problems(workflow({True: on})) == ["pull_request_target trigger"]


def test_the_on_key_is_read_whether_yaml_made_it_a_string_or_true() -> None:
    assert triggers({"on": "push"}) == {"push"}
    assert triggers({True: "push"}) == {"push"}
    assert triggers({}) == set()


@pytest.mark.parametrize("permissions", [None, "read-all", "write-all"])
def test_top_level_permissions_must_be_a_map(permissions: object) -> None:
    wf = workflow({"permissions": permissions})
    if permissions is None:
        del wf["permissions"]
    assert problems(wf) == ["top-level permissions must be a map, e.g. {contents: read}"]


def test_top_level_permissions_must_be_read_only() -> None:
    assert problems(workflow({"permissions": {"contents": "read", "id-token": "write"}})) == [
        "top-level permissions must be read-only; ask for more in the job that needs it"
    ]


def test_no_permissions_at_all_is_fine() -> None:
    assert problems(workflow({"permissions": {}})) == []


def test_a_job_with_write_all_is_refused() -> None:
    wf = workflow()
    wf["jobs"]["test"]["permissions"] = "write-all"
    assert problems(wf) == ["test: write-all"]


def test_an_oidc_token_needs_an_environment() -> None:
    wf = workflow()
    wf["jobs"]["test"]["permissions"] = {"contents": "read", "id-token": "write"}
    assert problems(wf) == ["test: id-token: write without an environment"]

    wf["jobs"]["test"]["environment"] = "aws"
    assert problems(wf) == []


@pytest.mark.parametrize(
    "ref",
    [
        "actions/checkout@v7",
        "actions/checkout@v7.0.1",
        "actions/checkout@main",
        "actions/checkout",
        f"actions/checkout@{SHA[:7]}",
        f"actions/checkout@{SHA.upper()}",
        "docker://alpine:3.20",
    ],
)
def test_an_action_not_pinned_to_a_commit_is_refused(ref: str) -> None:
    wf = workflow()
    wf["jobs"]["test"]["steps"].append({"uses": ref})
    assert problems(wf) == [f"test: {ref} isn't pinned to a commit SHA"]


def test_a_reusable_workflow_must_be_pinned_too() -> None:
    wf = workflow({"jobs": {"call": {"uses": "some-org/workflows/.github/workflows/x.yml@v1"}}})
    assert problems(wf) == ["call: some-org/workflows/.github/workflows/x.yml@v1 isn't pinned to a commit SHA"]


@pytest.mark.parametrize(
    "ref",
    [
        "./.github/actions/local",
        f"aws-actions/configure-aws-credentials@{SHA}",
        f"github/codeql-action/upload-sarif@{SHA}",
        "docker://alpine@sha256:" + "a" * 64,
    ],
)
def test_pinned_and_local_actions_pass(ref: str) -> None:
    wf = workflow()
    wf["jobs"]["test"]["steps"].append({"uses": ref})
    assert problems(wf) == []


def test_a_file_that_isnt_a_workflow_is_an_error(tmp_path: Path) -> None:
    path = tmp_path / "x.yml"
    path.write_text("- just a list\n", encoding="utf-8")
    with pytest.raises(ValueError, match="isn't a workflow"):
        load(path)
