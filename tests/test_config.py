from __future__ import annotations

from pathlib import Path

from aim_toolkit.config import DEFAULT_PRICING, compute_usd_cost, load_config


def test_load_config_missing_returns_defaults() -> None:
    cfg = load_config(None)
    assert cfg.main_branch == "main"
    assert cfg.model_implementation == "deepseek/deepseek-chat"
    assert cfg.model_validation == "deepseek/deepseek-reasoner"
    assert "deepseek/deepseek-chat" in cfg.pricing


def test_load_config_reads_fields(tmp_path: Path) -> None:
    path = tmp_path / "config.toml"
    path.write_text(
        """
[project]
name = "myapp"
main_branch = "trunk"

[paths]
requirements = "docs/REQ.md"

[models]
implementation = "deepseek/deepseek-chat"
validation = "deepseek/deepseek-reasoner"

[test]
command = "pytest -q"
timeout_seconds = 60

[pricing]
"deepseek/deepseek-chat" = { input = 0.30, output = 1.20 }
""",
        encoding="utf-8",
    )
    cfg = load_config(path)
    assert cfg.project_name == "myapp"
    assert cfg.main_branch == "trunk"
    assert cfg.requirements_path == "docs/REQ.md"
    assert cfg.test_command == "pytest -q"
    assert cfg.test_timeout_seconds == 60
    assert cfg.pricing["deepseek/deepseek-chat"].input == 0.30
    assert "deepseek/deepseek-reasoner" in cfg.pricing


def test_compute_usd_cost_applies_per_million_rate() -> None:
    pricing = {"deepseek/deepseek-chat": DEFAULT_PRICING["deepseek/deepseek-chat"]}
    usd = compute_usd_cost("deepseek/deepseek-chat", 1_000_000, 1_000_000, pricing)
    assert usd == round(0.27 + 1.10, 6)


def test_compute_usd_cost_unknown_model_returns_zero() -> None:
    assert compute_usd_cost("unknown/model", 100, 200, {}) == 0.0
