from pathlib import Path

import pytest

from scripts.check_images import compose_problems, dockerfile_problems, image_files, problems

ROOT = Path(__file__).parent.parent
FILES = image_files(ROOT)
DIGEST = "sha256:" + "a" * 64
PINNED = f"python:3.12@{DIGEST}"


def test_the_repos_image_files_are_found() -> None:
    assert [p.relative_to(ROOT).as_posix() for p in FILES] == [
        "Dockerfile",
        "ci/compose.yaml",
        "ci/zap/compose.yaml",
        "compose.yaml",
    ]


@pytest.mark.parametrize("path", FILES, ids=lambda p: p.relative_to(ROOT).as_posix())
def test_every_image_the_repo_pulls_is_pinned(path: Path) -> None:
    assert problems(path) == []


@pytest.mark.parametrize("path", FILES, ids=lambda p: p.relative_to(ROOT).as_posix())
def test_dropping_the_digests_from_the_repos_own_files_is_caught(path: Path, tmp_path: Path) -> None:
    text = path.read_text(encoding="utf-8")
    copy = tmp_path / path.name
    copy.write_text("\n".join(line.split("@sha256:")[0] for line in text.splitlines()), encoding="utf-8")
    # The Dockerfile's python image is used by two stages, so it's reported for each.
    assert len(problems(copy)) == text.count("@sha256:") + (path.name == "Dockerfile")


def test_other_names_are_found_and_installed_packages_are_not(tmp_path: Path) -> None:
    wanted = ["api.Dockerfile", "Dockerfile.dev", "compose.override.yml", "docker-compose.yml"]
    for name in [*wanted, "composer.yaml", "notes.md", ".venv/Dockerfile"]:
        (tmp_path / name).parent.mkdir(exist_ok=True)
        (tmp_path / name).touch()
    assert {p.name for p in image_files(tmp_path)} == set(wanted)


@pytest.mark.parametrize(
    "image", ["python", "python:3.12", "python:latest", f"python@{DIGEST[:-1]}", "python@sha256:" + "A" * 64]
)
def test_an_image_without_a_full_digest_is_refused(image: str) -> None:
    assert dockerfile_problems(f"FROM {image}\n") == [f"FROM: {image} isn't pinned by digest"]
    assert compose_problems({"services": {"db": {"image": image}}}) == [f"db: {image} isn't pinned by digest"]


@pytest.mark.parametrize(
    "dockerfile",
    [
        f"FROM {PINNED}",
        f"from --platform=linux/amd64 {PINNED} as base",
        "FROM scratch",
        f"ARG BASE={PINNED}\nFROM ${{BASE}}",
        f'ARG BASE="{PINNED}"\nFROM $BASE',
        f"ARG D={DIGEST}\nFROM python@$D",
        f"FROM {PINNED} AS Build\nFROM build\nCOPY --from=build /a /b\nCOPY --from=0 /a /b",
        f"# syntax=docker/dockerfile:1@{DIGEST}\nFROM {PINNED}",
        f"FROM {PINNED}\n# syntax=docker/dockerfile:1\n# FROM python:3.12",
        f"FROM {PINNED}\nRUN migrate --from=v1",
    ],
)
def test_pinned_images_and_earlier_stages_pass(dockerfile: str) -> None:
    assert dockerfile_problems(dockerfile) == []


@pytest.mark.parametrize(
    ("dockerfile", "problem"),
    [
        (f"# syntax=docker/dockerfile:1\nFROM {PINNED}", "syntax: docker/dockerfile:1"),
        (f"# escape=\\\n#syntax = docker/dockerfile:1\nFROM {PINNED}", "syntax: docker/dockerfile:1"),
        ("ARG BASE=python:3.12\nFROM ${BASE}", "FROM: python:3.12"),
        ("ARG BASE\nFROM ${BASE}", "FROM: ${BASE}"),
        ("FROM \\\n  python:3.12", "FROM: python:3.12"),
        (f"FROM {PINNED}\nCOPY --chown=1 --from=nginx:1 /a /b", "COPY: nginx:1"),
        (f"FROM {PINNED}\nRUN --mount=type=bind,from=nginx:1,target=/x ls", "RUN: nginx:1"),
        (f"FROM {PINNED}\nRUN --mount=from=nginx:1,target=/x ls", "RUN: nginx:1"),
        # A stage can only be used after it's defined; before that Docker pulls an image with its name.
        (f"FROM later\nFROM {PINNED} AS later", "FROM: later"),
        (f"FROM {PINNED}\nCOPY --from=7 /a /b", "COPY: 7"),
    ],
)
def test_the_less_obvious_ways_to_pull_a_tag_are_caught(dockerfile: str, problem: str) -> None:
    assert dockerfile_problems(dockerfile) == [f"{problem} isn't pinned by digest"]


def test_a_compose_service_that_builds_only_names_its_image() -> None:
    assert compose_problems({"services": {"api": {"build": ".", "image": "api:dev"}, "job": {"build": "."}}}) == []


@pytest.mark.parametrize("compose", [None, [], {}, {"services": None}])
def test_a_compose_file_without_services_is_an_error(compose: object) -> None:
    with pytest.raises(ValueError, match="not a compose file"):
        compose_problems(compose)


def test_a_dockerfile_without_a_from_is_an_error() -> None:
    with pytest.raises(ValueError, match="not a Dockerfile"):
        dockerfile_problems("# nothing here\n")
