from __future__ import annotations

import io
import re
from pathlib import Path

from aim_toolkit.correlation import CorrelationLogger, new_correlation_id, redact_api_key


CID_RE = re.compile(r"^init-[0-9a-z]+-[0-9a-f]{4}$")


def test_correlation_id_format() -> None:
    cid = new_correlation_id("init")
    assert CID_RE.match(cid), cid


def test_correlation_id_unique() -> None:
    ids = {new_correlation_id("validate") for _ in range(20)}
    assert len(ids) == 20


def test_logger_emits_to_stream_with_id() -> None:
    buf = io.StringIO()
    log = CorrelationLogger("init-abc-1234", stream=buf)
    log.info("hello")
    out = buf.getvalue()
    assert "[init-abc-1234]" in out
    assert "INFO: hello" in out


def test_logger_quiet_suppresses_info_but_not_error() -> None:
    buf = io.StringIO()
    log = CorrelationLogger("c-1-0000", stream=buf, quiet=True)
    log.info("hidden")
    log.error("visible")
    assert "hidden" not in buf.getvalue()
    assert "visible" in buf.getvalue()


def test_debug_log_only_with_debug_flag() -> None:
    buf = io.StringIO()
    log = CorrelationLogger("c-1-0000", stream=buf, debug=False)
    log.debug_log("no")
    assert buf.getvalue() == ""

    buf2 = io.StringIO()
    log2 = CorrelationLogger("c-1-0000", stream=buf2, debug=True)
    log2.debug_log("yes")
    assert "DEBUG: yes" in buf2.getvalue()


def test_debug_payload_writes_file(tmp_path: Path) -> None:
    dbg = tmp_path / "debug" / "c-1-0000.log"
    log = CorrelationLogger("c-1-0000", debug=True, debug_file_path=dbg)
    log.debug_payload("request", "hello world")
    assert dbg.exists()
    assert "--- request ---" in dbg.read_text(encoding="utf-8")
    assert "hello world" in dbg.read_text(encoding="utf-8")


def test_debug_payload_ignored_without_debug(tmp_path: Path) -> None:
    dbg = tmp_path / "debug" / "c-1-0000.log"
    log = CorrelationLogger("c-1-0000", debug=False, debug_file_path=dbg)
    log.debug_payload("request", "hello")
    assert not dbg.exists()


def test_redact_api_key() -> None:
    text = 'Authorization: Bearer sk-abc123'
    assert "sk-abc123" not in redact_api_key(text, "sk-abc123")
    assert "***REDACTED***" in redact_api_key(text, "sk-abc123")


def test_redact_api_key_noop_when_key_empty() -> None:
    assert redact_api_key("anything", None) == "anything"
