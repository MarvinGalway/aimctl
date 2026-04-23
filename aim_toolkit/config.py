from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

from .contracts import AimConfig, PricingEntry

if sys.version_info >= (3, 11):
    import tomllib
else:  # pragma: no cover
    import tomli as tomllib


DEFAULT_PRICING: dict[str, PricingEntry] = {
    "deepseek/deepseek-chat": PricingEntry(input=0.27, output=1.10),
    "deepseek/deepseek-reasoner": PricingEntry(input=0.55, output=2.19),
}


def load_config(path: Path | None) -> AimConfig:
    if path is None or not path.exists():
        return AimConfig(pricing=dict(DEFAULT_PRICING))

    with open(path, "rb") as fh:
        raw: dict[str, Any] = tomllib.load(fh)

    project = raw.get("project", {})
    paths = raw.get("paths", {})
    models = raw.get("models", {})
    test = raw.get("test", {})
    pricing_raw = raw.get("pricing", {})

    pricing: dict[str, PricingEntry] = {}
    for model_name, entry in pricing_raw.items():
        pricing[model_name] = PricingEntry(
            input=float(entry.get("input", 0.0)),
            output=float(entry.get("output", 0.0)),
        )
    for name, entry in DEFAULT_PRICING.items():
        pricing.setdefault(name, entry)

    return AimConfig(
        project_name=str(project.get("name", "")),
        main_branch=str(project.get("main_branch", "main")),
        worktree_parent=paths.get("worktree_parent"),
        requirements_path=str(paths.get("requirements", "REQUIREMENTS.md")),
        agent_md_path=str(paths.get("agent_md", "AGENT.md")),
        model_implementation=str(models.get("implementation", "deepseek/deepseek-chat")),
        model_validation=str(models.get("validation", "deepseek/deepseek-reasoner")),
        test_command=str(test.get("command", "pytest")),
        test_timeout_seconds=int(test.get("timeout_seconds", 300)),
        pricing=pricing,
    )


def compute_usd_cost(
    model_config_key: str,
    input_tokens: int,
    output_tokens: int,
    pricing: dict[str, PricingEntry],
) -> float:
    entry = pricing.get(model_config_key)
    if entry is None:
        return 0.0
    return round(
        (input_tokens / 1_000_000) * entry.input
        + (output_tokens / 1_000_000) * entry.output,
        6,
    )
