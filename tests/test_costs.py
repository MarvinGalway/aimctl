from __future__ import annotations

import json
import re
from pathlib import Path

from aim_toolkit.contracts import CostEntry
from aim_toolkit.costs import append_cost, iso_now


def test_iso_now_format() -> None:
    assert re.match(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$", iso_now())


def test_append_cost_creates_parent_dir(tmp_path: Path) -> None:
    p = tmp_path / "nested" / "costs.jsonl"
    entry = CostEntry(
        ts="2026-04-24T00:00:00Z",
        phase=None,
        subcommand="init",
        model="deepseek/deepseek-chat",
        input_tokens=100,
        output_tokens=200,
        usd=0.0025,
        correlation_id="init-aaa-0000",
    )
    append_cost(p, entry)
    assert p.exists()
    line = p.read_text(encoding="utf-8").strip()
    data = json.loads(line)
    assert data["correlation_id"] == "init-aaa-0000"
    assert data["input_tokens"] == 100


def test_append_cost_is_additive(tmp_path: Path) -> None:
    p = tmp_path / "costs.jsonl"
    for i in range(3):
        append_cost(
            p,
            CostEntry(
                ts=iso_now(),
                phase=i,
                subcommand="validate",
                model="deepseek/deepseek-reasoner",
                input_tokens=10,
                output_tokens=20,
                usd=0.0,
                correlation_id=f"c-{i}-0000",
            ),
        )
    lines = p.read_text(encoding="utf-8").strip().splitlines()
    assert len(lines) == 3
    assert all(json.loads(line)["model"] == "deepseek/deepseek-reasoner" for line in lines)
