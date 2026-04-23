from __future__ import annotations

import subprocess
from pathlib import Path

import pytest


@pytest.fixture
def tmp_git_repo(tmp_path: Path) -> Path:
    subprocess.run(["git", "init", "-q", "-b", "main", str(tmp_path)], check=True)
    subprocess.run(
        ["git", "-C", str(tmp_path), "config", "user.email", "test@example.com"],
        check=True,
    )
    subprocess.run(
        ["git", "-C", str(tmp_path), "config", "user.name", "Test"],
        check=True,
    )
    return tmp_path


MINIMAL_REQUIREMENTS = """---
aim-role: requirements
project: test-proj
---

# REQUIREMENTS — Test Project

## 1. Problem Statement
A toy project.

## 2. Tech Stack
- Python 3.10+

## 3. Acceptance Criteria
- AC-01: Component X must do Y.
- AC-02: Component X must handle Z.
- AC-03: Output must be serialized as JSON.
"""


@pytest.fixture
def requirements_fixture(tmp_git_repo: Path) -> Path:
    path = tmp_git_repo / "REQUIREMENTS.md"
    path.write_text(MINIMAL_REQUIREMENTS, encoding="utf-8")
    return path


SAMPLE_PHASE_RESPONSE = """```phase
NUMBER: 1
TITLE: Core scaffold
GOAL: Component X produces Y in happy path
COVERS: AC-01
NOTES: Minimal vertical slice.
```

```phase
NUMBER: 2
TITLE: Edge cases
GOAL: Component X rejects invalid inputs gracefully
COVERS: AC-02
```

```phase
NUMBER: 3
TITLE: JSON serialization
GOAL: All outputs are serialized as JSON
COVERS: AC-03
NOTES: Depends on phase 1.
```
"""


@pytest.fixture
def sample_phase_response() -> str:
    return SAMPLE_PHASE_RESPONSE
