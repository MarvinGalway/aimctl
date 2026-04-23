from __future__ import annotations

import pytest

from aim_toolkit.errors import DeepSeekApiError
from aim_toolkit.template_parser import number_is_sentinel, parse_phase_blocks


def test_parse_three_phase_blocks(sample_phase_response: str) -> None:
    phases = parse_phase_blocks(sample_phase_response)
    assert [p.number for p in phases] == [1, 2, 3]
    assert phases[0].title == "Core scaffold"
    assert "AC-01" in phases[0].acceptance_criteria
    assert "# Phase 1 — Core scaffold" in phases[0].body
    assert "## Acceptance Criteria Covered" in phases[0].body


def test_parse_sorts_by_number() -> None:
    text = """```phase
NUMBER: 2
TITLE: B
GOAL: g
COVERS: AC-02
```

```phase
NUMBER: 1
TITLE: A
GOAL: g
COVERS: AC-01
```
"""
    phases = parse_phase_blocks(text)
    assert [p.number for p in phases] == [1, 2]


def test_parse_raises_on_no_blocks() -> None:
    with pytest.raises(DeepSeekApiError):
        parse_phase_blocks("The model said hi but emitted no blocks.")


def test_parse_raises_on_non_integer_number() -> None:
    text = "```phase\nNUMBER: foo\nTITLE: X\nGOAL: g\nCOVERS: AC-01\n```\n"
    with pytest.raises(DeepSeekApiError):
        parse_phase_blocks(text)


def test_sentinel_detection() -> None:
    text = "```phase\nNUMBER: 0\nTITLE: REQUIREMENTS_UNCLEAR\nGOAL: n/a\nCOVERS:\nNOTES: No ACs found.\n```\n"
    phases = parse_phase_blocks(text)
    assert number_is_sentinel(phases)
    assert phases[0].number == 0


def test_body_contains_aim_six_steps(sample_phase_response: str) -> None:
    phases = parse_phase_blocks(sample_phase_response)
    body = phases[0].body
    for step in ("Step 0", "Step 1", "Step 2", "Step 3", "Step 4", "Step 5"):
        assert step in body
