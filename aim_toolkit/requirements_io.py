from __future__ import annotations

import re
from pathlib import Path

from .errors import MissingFileError

FRONTMATTER_RE = re.compile(r"^---\s*\n(.*?\n)---\s*\n", re.DOTALL)
AIM_ROLE_RE = re.compile(r"^\s*aim-role\s*:\s*requirements\s*$", re.MULTILINE)
AC_LINE_RE = re.compile(r"^\s*-?\s*\**AC-(\d{2,3})\s*\**\s*:\s*(.+?)\s*$", re.MULTILINE)

CONVENTION_FILENAMES: tuple[str, ...] = (
    "REQUIREMENTS.md",
    "SPECS.md",
    "PRD.md",
    "RFC.md",
)
CONVENTION_GLOB_DOCS = "docs/requirements*.md"


def detect_requirements_file(repo_root: Path) -> Path:
    for md in sorted(repo_root.glob("*.md")):
        if _has_aim_role_requirements(md):
            return md
    docs = repo_root / "docs"
    if docs.is_dir():
        for md in sorted(docs.glob("*.md")):
            if _has_aim_role_requirements(md):
                return md

    for name in CONVENTION_FILENAMES:
        candidate = repo_root / name
        if candidate.is_file():
            return candidate
    if docs.is_dir():
        for md in sorted(docs.glob("requirements*.md")):
            if md.is_file():
                return md

    raise MissingFileError(
        "No requirements file found. Add `aim-role: requirements` to its frontmatter "
        "or name it REQUIREMENTS.md at the repo root."
    )


def _has_aim_role_requirements(path: Path) -> bool:
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return False
    match = FRONTMATTER_RE.match(text)
    if not match:
        return False
    return bool(AIM_ROLE_RE.search(match.group(1)))


def extract_acceptance_criteria(text: str) -> list[tuple[str, str]]:
    out: list[tuple[str, str]] = []
    seen: set[str] = set()
    for m in AC_LINE_RE.finditer(text):
        ac_id = f"AC-{m.group(1)}"
        if ac_id in seen:
            continue
        seen.add(ac_id)
        out.append((ac_id, m.group(2).strip()))
    return out
