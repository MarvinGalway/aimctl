from __future__ import annotations

from datetime import date

from .contracts import PhaseTemplate


def render_todo(
    phases: list[PhaseTemplate],
    acceptance_criteria: list[tuple[str, str]],
    *,
    chub_available: bool,
    today: date | None = None,
) -> str:
    today = today or date.today()
    lines = [
        "# Project TODO",
        f"_Last updated: {today.isoformat()}_",
        "",
        "## Environment",
        f"- chub: {'available' if chub_available else 'unavailable'}",
        "",
        "## Acceptance Criteria",
    ]
    if acceptance_criteria:
        lines.extend(f"- [ ] {ac_id}: {text}" for ac_id, text in acceptance_criteria)
    else:
        lines.append("- [ ] (none extracted — strengthen REQUIREMENTS.md)")
    lines.append("")

    for phase in phases:
        lines.extend(
            [
                f"## Phase {phase.number} — {phase.title}",
                f"_Goal: {phase.goal}_",
                f"- [ ] {phase.number} · Step 0 — Sentinel",
                f"- [ ] {phase.number} · Step 1 — Blueprint",
                f"- [ ] {phase.number} · Step 2 — Red Loop",
                f"- [ ] {phase.number} · Step 3 — Green Loop",
                f"- [ ] {phase.number} · Step 4 — Wire",
                f"- [ ] {phase.number} · Step 5 — Validation",
                "",
            ]
        )
    return "\n".join(lines)
