from __future__ import annotations

import logging
import os
import secrets
import sys
import time
from typing import TextIO


def new_correlation_id(command: str) -> str:
    ts36 = _base36(int(time.time() * 1000))
    rand = secrets.token_hex(2)
    return f"{command}-{ts36}-{rand}"


def _base36(n: int) -> str:
    if n == 0:
        return "0"
    chars = "0123456789abcdefghijklmnopqrstuvwxyz"
    out = []
    while n:
        n, rem = divmod(n, 36)
        out.append(chars[rem])
    return "".join(reversed(out))


class CorrelationLogger:
    def __init__(
        self,
        correlation_id: str,
        *,
        stream: TextIO | None = None,
        quiet: bool = False,
        debug: bool = False,
        debug_file_path: os.PathLike[str] | str | None = None,
    ) -> None:
        self.correlation_id = correlation_id
        self.stream = stream if stream is not None else sys.stderr
        self.quiet = quiet
        self.debug = debug
        self.debug_file_path = debug_file_path

    def info(self, message: str) -> None:
        if self.quiet:
            return
        self._emit("INFO", message)

    def warn(self, message: str) -> None:
        self._emit("WARN", message)

    def error(self, message: str) -> None:
        self._emit("ERROR", message)

    def debug_log(self, message: str) -> None:
        if not self.debug:
            return
        self._emit("DEBUG", message)

    def debug_payload(self, label: str, payload: str) -> None:
        if not self.debug or self.debug_file_path is None:
            return
        path = os.fspath(self.debug_file_path)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "a", encoding="utf-8") as fh:
            fh.write(f"--- {label} ---\n{payload}\n")

    def _emit(self, level: str, message: str) -> None:
        print(f"[{self.correlation_id}] {level}: {message}", file=self.stream, flush=True)


def redact_api_key(text: str, key: str | None) -> str:
    if not key:
        return text
    return text.replace(key, "***REDACTED***")
