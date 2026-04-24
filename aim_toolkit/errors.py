from __future__ import annotations

from .exit_codes import ExitCode


class AimError(Exception):
    exit_code: ExitCode = ExitCode.GENERIC_ERROR

    def __init__(
        self,
        message: str,
        *,
        exit_code: ExitCode | None = None,
        hint: str | None = None,
    ) -> None:
        super().__init__(message)
        self.hint = hint
        if exit_code is not None:
            self.exit_code = exit_code


class BadArgumentsError(AimError):
    exit_code = ExitCode.BAD_ARGS


class NotInGitRepoError(AimError):
    exit_code = ExitCode.NOT_IN_GIT


class MissingFileError(AimError):
    exit_code = ExitCode.MISSING_FILE


class MissingApiKeyError(AimError):
    exit_code = ExitCode.MISSING_API_KEY


class DeepSeekApiError(AimError):
    exit_code = ExitCode.API_ERROR


class DeepSeekAuthError(DeepSeekApiError):
    exit_code = ExitCode.API_AUTH_ERROR


class DeepSeekRateLimitError(DeepSeekApiError):
    exit_code = ExitCode.API_RATE_LIMIT


class GitError(AimError):
    exit_code = ExitCode.GIT_ERROR


class WorktreeExistsError(AimError):
    exit_code = ExitCode.WORKTREE_EXISTS


class WorktreeMissingError(AimError):
    exit_code = ExitCode.WORKTREE_MISSING
