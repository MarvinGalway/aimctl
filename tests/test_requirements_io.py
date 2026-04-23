from __future__ import annotations

from pathlib import Path

import pytest

from aim_toolkit.errors import MissingFileError
from aim_toolkit.requirements_io import detect_requirements_file, extract_acceptance_criteria


def _write(p: Path, text: str) -> Path:
    p.write_text(text, encoding="utf-8")
    return p


def test_detect_by_frontmatter_tag(tmp_path: Path) -> None:
    target = _write(
        tmp_path / "custom.md",
        "---\naim-role: requirements\n---\n# Custom\n- AC-01: x\n",
    )
    _write(tmp_path / "REQUIREMENTS.md", "# Not tagged\n")
    assert detect_requirements_file(tmp_path) == target


def test_detect_frontmatter_in_docs_directory(tmp_path: Path) -> None:
    (tmp_path / "docs").mkdir()
    target = _write(
        tmp_path / "docs" / "spec.md",
        "---\naim-role: requirements\n---\n# x\n",
    )
    assert detect_requirements_file(tmp_path) == target


def test_convention_fallback_requirements_md(tmp_path: Path) -> None:
    target = _write(tmp_path / "REQUIREMENTS.md", "# r\n- AC-01: x\n")
    assert detect_requirements_file(tmp_path) == target


def test_convention_fallback_order_specs_before_prd(tmp_path: Path) -> None:
    _write(tmp_path / "PRD.md", "x")
    target = _write(tmp_path / "SPECS.md", "x")
    assert detect_requirements_file(tmp_path) == target


def test_raises_when_no_requirements(tmp_path: Path) -> None:
    with pytest.raises(MissingFileError):
        detect_requirements_file(tmp_path)


def test_extract_acs_dash_prefix() -> None:
    text = "- AC-01: First.\n- AC-02: Second.\n"
    assert extract_acceptance_criteria(text) == [
        ("AC-01", "First."),
        ("AC-02", "Second."),
    ]


def test_extract_acs_bold_marker() -> None:
    text = "**AC-10**: Bolded.\nAC-20: Plain.\n"
    acs = extract_acceptance_criteria(text)
    assert ("AC-10", "Bolded.") in acs
    assert ("AC-20", "Plain.") in acs


def test_extract_acs_deduplicates() -> None:
    text = "- AC-01: A\n- AC-01: A\n- AC-02: B\n"
    assert extract_acceptance_criteria(text) == [
        ("AC-01", "A"),
        ("AC-02", "B"),
    ]


def test_extract_acs_empty_when_none() -> None:
    assert extract_acceptance_criteria("no acs here") == []
