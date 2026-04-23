from __future__ import annotations

import re

from .contracts import PhaseTemplate
from .errors import DeepSeekApiError

PHASE_BLOCK_RE = re.compile(r"```phase\s*\n(.*?)\n```", re.DOTALL)
FIELD_RE = re.compile(r"^([A-Z]+)\s*:\s*(.*)$")


def parse_phase_blocks(response_text: str) -> list[PhaseTemplate]:
    blocks = PHASE_BLOCK_RE.findall(response_text)
    if not blocks:
        raise DeepSeekApiError(
            "Template-generation response contained no ```phase blocks"
        )

    phases: list[PhaseTemplate] = []
    for raw in blocks:
        fields = _parse_block(raw)
        number_str = fields.get("NUMBER", "").strip()
        try:
            number = int(number_str)
        except ValueError as exc:
            raise DeepSeekApiError(f"Phase block has non-integer NUMBER: {number_str!r}") from exc

        title = fields.get("TITLE", "").strip()
        goal = fields.get("GOAL", "").strip()
        covers_raw = fields.get("COVERS", "")
        notes = fields.get("NOTES", "").strip()

        ac_ids = [tok.strip() for tok in covers_raw.split(",") if tok.strip()]

        body = _render_phase_body(number, title, goal, ac_ids, notes)
        phases.append(
            PhaseTemplate(
                number=number,
                title=title,
                goal=goal,
                acceptance_criteria=ac_ids,
                body=body,
            )
        )

    if number_is_sentinel(phases):
        return phases

    phases.sort(key=lambda p: p.number)
    return phases


def number_is_sentinel(phases: list[PhaseTemplate]) -> bool:
    return len(phases) == 1 and phases[0].number == 0


def _parse_block(raw: str) -> dict[str, str]:
    fields: dict[str, str] = {}
    current_key: str | None = None
    for line in raw.splitlines():
        m = FIELD_RE.match(line)
        if m:
            current_key = m.group(1).strip()
            fields[current_key] = m.group(2).strip()
        elif current_key is not None and line.strip():
            fields[current_key] = (fields[current_key] + " " + line.strip()).strip()
    return fields


def _render_phase_body(
    number: int,
    title: str,
    goal: str,
    ac_ids: list[str],
    notes: str,
) -> str:
    lines = [
        f"# Phase {number} — {title}",
        "",
        "## Goal",
        goal or "(to be filled in)",
        "",
        "## Acceptance Criteria Covered",
    ]
    if ac_ids:
        lines.extend(f"- {ac}" for ac in ac_ids)
    else:
        lines.append("- (none identified)")
    lines.extend(
        [
            "",
            "## Steps",
            "- [ ] Step 0 — Sentinel",
            "- [ ] Step 1 — Blueprint",
            "- [ ] Step 2 — Red Loop",
            "- [ ] Step 3 — Green Loop",
            "- [ ] Step 4 — Wire",
            "- [ ] Step 5 — Validation",
            "",
            "## Notes",
            notes or "(none)",
            "",
            "## Status",
            "- [ ] Not started",
            "",
            "## Validation Result",
            "[To be filled in during Step 5]",
            "",
        ]
    )
    return "\n".join(lines)
