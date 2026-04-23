from __future__ import annotations

import io
import json
from dataclasses import dataclass
from typing import Any

import pytest

from aim_toolkit.api import DeepSeekClient, normalize_model_name
from aim_toolkit.contracts import ChatMessage
from aim_toolkit.correlation import CorrelationLogger
from aim_toolkit.errors import DeepSeekApiError, DeepSeekAuthError, DeepSeekRateLimitError


@dataclass
class FakeResponse:
    status_code: int
    body: dict[str, Any] | str = ""

    @property
    def text(self) -> str:
        return self.body if isinstance(self.body, str) else json.dumps(self.body)

    def json(self) -> Any:
        return self.body if not isinstance(self.body, str) else json.loads(self.body)


class FakeSession:
    def __init__(self, responses: list[FakeResponse]) -> None:
        self._responses = list(responses)
        self.calls: list[dict[str, Any]] = []

    def post(self, url, *, json, headers, timeout):  # noqa: A002
        self.calls.append({"url": url, "json": json, "headers": headers, "timeout": timeout})
        return self._responses.pop(0)


def _logger(buf: io.StringIO | None = None) -> CorrelationLogger:
    return CorrelationLogger("init-aaa-0000", stream=buf or io.StringIO())


def _happy_response() -> FakeResponse:
    return FakeResponse(
        200,
        {
            "choices": [{"message": {"content": "hi"}}],
            "usage": {"prompt_tokens": 5, "completion_tokens": 7},
        },
    )


def test_normalize_model_strips_provider_prefix() -> None:
    assert normalize_model_name("deepseek/deepseek-chat") == "deepseek-chat"
    assert normalize_model_name("deepseek-reasoner") == "deepseek-reasoner"


def test_chat_happy_path() -> None:
    session = FakeSession([_happy_response()])
    client = DeepSeekClient(api_key="sk-x", logger=_logger(), session=session)
    resp = client.chat("deepseek/deepseek-chat", [ChatMessage(role="user", content="yo")])
    assert resp.content == "hi"
    assert resp.input_tokens == 5
    assert resp.output_tokens == 7
    assert session.calls[0]["json"]["model"] == "deepseek-chat"
    assert session.calls[0]["headers"]["Authorization"] == "Bearer sk-x"


def test_chat_401_raises_auth_error() -> None:
    session = FakeSession([FakeResponse(401, "unauthorized")])
    client = DeepSeekClient(api_key="sk-x", logger=_logger(), session=session)
    with pytest.raises(DeepSeekAuthError):
        client.chat("deepseek-chat", [ChatMessage(role="user", content="x")])


def test_chat_429_retries_then_fails() -> None:
    session = FakeSession([FakeResponse(429, "rate limit")] * 3)
    sleeps: list[float] = []
    client = DeepSeekClient(
        api_key="sk-x",
        logger=_logger(),
        session=session,
        sleep=sleeps.append,
    )
    with pytest.raises(DeepSeekRateLimitError):
        client.chat("deepseek-chat", [ChatMessage(role="user", content="x")])
    assert len(session.calls) == 3
    assert len(sleeps) >= 2


def test_chat_429_then_success() -> None:
    session = FakeSession([FakeResponse(429, "slow"), _happy_response()])
    client = DeepSeekClient(api_key="sk-x", logger=_logger(), session=session, sleep=lambda _s: None)
    resp = client.chat("deepseek-chat", [ChatMessage(role="user", content="x")])
    assert resp.content == "hi"


def test_chat_5xx_single_retry_then_fails() -> None:
    session = FakeSession([FakeResponse(503, "down"), FakeResponse(503, "down")])
    sleeps: list[float] = []
    client = DeepSeekClient(
        api_key="sk-x",
        logger=_logger(),
        session=session,
        sleep=sleeps.append,
    )
    with pytest.raises(DeepSeekApiError):
        client.chat("deepseek-chat", [ChatMessage(role="user", content="x")])
    assert len(session.calls) == 2
    assert sleeps == [2.0]


def test_chat_5xx_then_success() -> None:
    session = FakeSession([FakeResponse(500, "oops"), _happy_response()])
    client = DeepSeekClient(api_key="sk-x", logger=_logger(), session=session, sleep=lambda _s: None)
    resp = client.chat("deepseek-chat", [ChatMessage(role="user", content="x")])
    assert resp.content == "hi"


def test_chat_malformed_response_raises() -> None:
    session = FakeSession([FakeResponse(200, {"choices": []})])
    client = DeepSeekClient(api_key="sk-x", logger=_logger(), session=session)
    with pytest.raises(DeepSeekApiError):
        client.chat("deepseek-chat", [ChatMessage(role="user", content="x")])


def test_debug_payload_redacts_api_key(tmp_path) -> None:
    dbg = tmp_path / "debug" / "init-aaa-0000.log"
    logger = CorrelationLogger(
        "init-aaa-0000",
        debug=True,
        debug_file_path=dbg,
    )
    session = FakeSession([_happy_response()])
    client = DeepSeekClient(api_key="sk-secret", logger=logger, session=session)
    client.chat("deepseek-chat", [ChatMessage(role="user", content="x")])
    text = dbg.read_text(encoding="utf-8")
    assert "sk-secret" not in text
