"""Every container image the repo pulls is pinned by digest (THREAT_MODEL T3): a tag can be moved to other code.

tests/test_check_images.py runs this over each Dockerfile and compose file, so an unpinned image fails CI.
"""

import re
from itertools import takewhile
from pathlib import Path
from typing import Any

import yaml

PINNED = re.compile(r"\S+@sha256:[0-9a-f]{64}")
VARIABLE = re.compile(r"\$(?:\{(\w+)\}|(\w+))")
# The parser BuildKit downloads to read the file. Docker only honours these before the first instruction.
DIRECTIVE = re.compile(r"#\s*(\w+)\s*=\s*(\S+)")
SKIPPED_DIRS = {".git", ".venv", ".terraform", "node_modules"}


def image_files(root: Path) -> list[Path]:
    names = re.compile(r"(.+\.)?dockerfile(\..+)?|(docker-)?compose(\..+)?\.ya?ml", re.IGNORECASE)
    found = [
        path
        for path in root.rglob("*")
        if names.fullmatch(path.name) and not SKIPPED_DIRS & set(path.relative_to(root).parts) and path.is_file()
    ]
    # By text: Windows sorts paths without regard to case, Linux doesn't.
    return sorted(found, key=lambda path: path.as_posix())


def problems(path: Path) -> list[str]:
    text = path.read_text(encoding="utf-8")
    if path.suffix in {".yml", ".yaml"}:
        return compose_problems(yaml.safe_load(text))
    return dockerfile_problems(text)


def compose_problems(compose: Any) -> list[str]:
    services = compose.get("services") if isinstance(compose, dict) else None
    if not isinstance(services, dict):
        raise ValueError("no services: not a compose file")
    found = []
    for name, service in services.items():
        image = service.get("image")
        # With `build`, `image` only names the result; the Dockerfile is checked by itself.
        if image is not None and "build" not in service and not PINNED.fullmatch(str(image)):
            found.append(f"{name}: {image} isn't pinned by digest")
    return found


def dockerfile_problems(text: str) -> list[str]:
    found = []
    syntax = _syntax_directive(text)
    if syntax and not PINNED.fullmatch(syntax):
        found.append(f"syntax: {syntax} isn't pinned by digest")

    args: dict[str, str] = {}
    stages: list[str] = []
    for keyword, rest in _instructions(text):
        if keyword == "ARG" and not stages:
            # Only an ARG before the first FROM can be used in a FROM.
            name, _, default = rest.partition("=")
            args[name.strip()] = default.strip().strip("\"'")
        elif keyword == "FROM":
            words = [word for word in rest.split() if not word.startswith("--")]
            found += _check(_resolve(words[0], args), stages, "FROM")
            stages.append(words[2].lower() if len(words) == 3 else "")
        else:
            # COPY --from=<image>, and RUN --mount=type=bind,from=<image>, pull an image too.
            # Docker's own flags come first; a --from later on belongs to the command being run.
            for flag in takewhile(lambda word: word.startswith("--"), rest.split()):
                if source := re.match(r"--(?:from=|mount=(?:.*,)?from=)([^,]+)", flag):
                    found += _check(source[1], stages, keyword)
    if not stages:
        raise ValueError("no FROM: not a Dockerfile")
    return found


def _check(image: str, stages: list[str], where: str) -> list[str]:
    earlier_stage = image.lower() in stages or (where != "FROM" and image.isdigit() and int(image) < len(stages))
    if earlier_stage or image == "scratch" or PINNED.fullmatch(image):
        return []
    return [f"{where}: {image} isn't pinned by digest"]


def _resolve(image: str, args: dict[str, str]) -> str:
    # An ARG with no default is left as written, so it's reported: the build would decide what it is.
    return VARIABLE.sub(lambda m: args.get(m[1] or m[2]) or m[0], image)


def _syntax_directive(text: str) -> str | None:
    for line in text.splitlines():
        directive = DIRECTIVE.fullmatch(line.strip())
        if not directive:
            return None
        if directive[1].lower() == "syntax":
            return directive[2]
    return None


def _instructions(text: str) -> list[tuple[str, str]]:
    lines = [line for line in text.splitlines() if line.strip() and not line.lstrip().startswith("#")]
    joined = re.sub(r"\\[ \t]*\n", " ", "\n".join(lines))
    found = []
    for line in joined.splitlines():
        keyword, _, rest = line.strip().partition(" ")
        found.append((keyword.upper(), rest.strip()))
    return found
