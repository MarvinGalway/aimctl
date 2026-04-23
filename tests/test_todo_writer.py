from __future__ import annotations

from datetime import date

from aim_toolkit.contracts import PhaseTemplate
from aim_toolkit.todo_writer import render_todo


def _phase(n: int, title: str, goal: str) -> PhaseTemplate:
    return PhaseTemplate(number=n, title=title, goal=goal, acceptance_criteria=[], body="")


def test_render_todo_includes_date_chub_acs_phases() -> None:
    out = render_todo(
        [_phase(1, "A", "g1"), _phase(2, "B", "g2")],
        [("AC-01", "first"), ("AC-02", "second")],
        chub_available=True,
        today=date(2026, 4, 24),
    )
    assert "_Last updated: 2026-04-24_" in out
    assert "chub: available" in out
    assert "- [ ] AC-01: first" in out
    assert "## Phase 1 — A" in out
    assert "## Phase 2 — B" in out
    assert "- [ ] 1 · Step 0 — Sentinel" in out


def test_render_todo_chub_unavailable() -> None:
    out = render_todo([], [], chub_available=False)
    assert "chub: unavailable" in out
    assert "(none extracted" in out
