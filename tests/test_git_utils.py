from __future__ import annotations

from pathlib import Path

import pytest

from aim_toolkit.errors import NotInGitRepoError
from aim_toolkit.git_utils import ensure_gitignore_entry, find_git_repo_root


def test_find_git_repo_root(tmp_git_repo: Path) -> None:
    assert find_git_repo_root(tmp_git_repo) == tmp_git_repo
    sub = tmp_git_repo / "sub"
    sub.mkdir()
    assert find_git_repo_root(sub) == tmp_git_repo


def test_find_git_repo_root_raises_outside_repo(tmp_path: Path) -> None:
    with pytest.raises(NotInGitRepoError):
        find_git_repo_root(tmp_path)


def test_gitignore_created_when_absent(tmp_path: Path) -> None:
    ensure_gitignore_entry(tmp_path, [".ai/", "!.ai-templates/"])
    text = (tmp_path / ".gitignore").read_text(encoding="utf-8")
    assert ".ai/" in text.splitlines()
    assert "!.ai-templates/" in text.splitlines()


def test_gitignore_appends_missing_entries(tmp_path: Path) -> None:
    (tmp_path / ".gitignore").write_text("node_modules/\n", encoding="utf-8")
    ensure_gitignore_entry(tmp_path, [".ai/", "!.ai-templates/"])
    text = (tmp_path / ".gitignore").read_text(encoding="utf-8")
    assert "node_modules/" in text
    assert ".ai/" in text
    assert text.count(".ai/\n") == 1


def test_gitignore_is_idempotent(tmp_path: Path) -> None:
    (tmp_path / ".gitignore").write_text(".ai/\n", encoding="utf-8")
    ensure_gitignore_entry(tmp_path, [".ai/"])
    assert (tmp_path / ".gitignore").read_text(encoding="utf-8") == ".ai/\n"
