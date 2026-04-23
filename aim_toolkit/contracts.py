from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal


@dataclass(frozen=True)
class PricingEntry:
    input: float
    output: float


@dataclass(frozen=True)
class AimConfig:
    project_name: str = ""
    main_branch: str = "main"
    worktree_parent: str | None = None
    requirements_path: str = "REQUIREMENTS.md"
    agent_md_path: str = "AGENT.md"
    model_implementation: str = "deepseek/deepseek-chat"
    model_validation: str = "deepseek/deepseek-reasoner"
    test_command: str = "pytest"
    test_timeout_seconds: int = 300
    pricing: dict[str, PricingEntry] = field(default_factory=dict)


@dataclass(frozen=True)
class PhaseTemplate:
    number: int
    title: str
    goal: str
    acceptance_criteria: list[str]
    body: str


@dataclass(frozen=True)
class CostEntry:
    ts: str
    phase: int | None
    subcommand: str
    model: str
    input_tokens: int
    output_tokens: int
    usd: float
    correlation_id: str


@dataclass(frozen=True)
class ChatMessage:
    role: Literal["system", "user", "assistant"]
    content: str


@dataclass(frozen=True)
class ChatResponse:
    content: str
    input_tokens: int
    output_tokens: int
    model: str
