from __future__ import annotations

import json
import time
from typing import Any

import requests

from .contracts import ChatMessage, ChatResponse
from .correlation import CorrelationLogger, redact_api_key
from .errors import DeepSeekApiError, DeepSeekAuthError, DeepSeekRateLimitError

DEEPSEEK_BASE_URL = "https://api.deepseek.com"
CHAT_COMPLETIONS_PATH = "/chat/completions"


def normalize_model_name(model: str) -> str:
    if model.startswith("deepseek/"):
        return model[len("deepseek/") :]
    return model


class DeepSeekClient:
    def __init__(
        self,
        api_key: str,
        *,
        base_url: str = DEEPSEEK_BASE_URL,
        logger: CorrelationLogger,
        timeout_seconds: float = 120.0,
        session: requests.Session | None = None,
        sleep: Any = time.sleep,
    ) -> None:
        self.api_key = api_key
        self.base_url = base_url.rstrip("/")
        self.logger = logger
        self.timeout_seconds = timeout_seconds
        self.session = session if session is not None else requests.Session()
        self._sleep = sleep

    def chat(
        self,
        model: str,
        messages: list[ChatMessage],
        *,
        temperature: float | None = None,
    ) -> ChatResponse:
        url = f"{self.base_url}{CHAT_COMPLETIONS_PATH}"
        api_model = normalize_model_name(model)
        payload: dict[str, Any] = {
            "model": api_model,
            "messages": [{"role": m.role, "content": m.content} for m in messages],
        }
        if temperature is not None:
            payload["temperature"] = temperature

        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }

        self.logger.debug_payload(
            "request",
            redact_api_key(json.dumps({"url": url, "headers": {k: v for k, v in headers.items() if k != "Authorization"}, "payload": payload}, indent=2), self.api_key),
        )

        response = self._request_with_retry(url, headers, payload)
        data = response.json()

        self.logger.debug_payload(
            "response",
            redact_api_key(json.dumps(data, indent=2), self.api_key),
        )

        try:
            content = data["choices"][0]["message"]["content"]
            usage = data.get("usage", {})
            input_tokens = int(usage.get("prompt_tokens", 0))
            output_tokens = int(usage.get("completion_tokens", 0))
        except (KeyError, IndexError, TypeError) as exc:
            raise DeepSeekApiError(f"Malformed DeepSeek response: {exc}") from exc

        return ChatResponse(
            content=content,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            model=api_model,
        )

    def _request_with_retry(
        self,
        url: str,
        headers: dict[str, str],
        payload: dict[str, Any],
    ) -> requests.Response:
        max_429_attempts = 3
        backoff_base = 1.0
        attempt_429 = 0
        attempted_5xx_retry = False

        while True:
            try:
                resp = self.session.post(
                    url,
                    json=payload,
                    headers=headers,
                    timeout=self.timeout_seconds,
                )
            except requests.Timeout as exc:
                raise DeepSeekApiError(f"DeepSeek API timeout after {self.timeout_seconds}s") from exc
            except requests.RequestException as exc:
                raise DeepSeekApiError(f"DeepSeek API request failed: {exc}") from exc

            status = resp.status_code

            if status == 401:
                raise DeepSeekAuthError("DeepSeek API returned 401; check DEEPSEEK_API_KEY")

            if status == 429:
                attempt_429 += 1
                if attempt_429 >= max_429_attempts:
                    raise DeepSeekRateLimitError(
                        f"DeepSeek API rate limit exceeded after {attempt_429} attempts"
                    )
                delay = backoff_base * (2 ** (attempt_429 - 1))
                self.logger.warn(f"DeepSeek 429; retry {attempt_429}/{max_429_attempts - 1} after {delay}s")
                self._sleep(delay)
                continue

            if 500 <= status < 600:
                if attempted_5xx_retry:
                    raise DeepSeekApiError(f"DeepSeek API returned {status} after retry")
                attempted_5xx_retry = True
                self.logger.warn(f"DeepSeek {status}; single retry after 2s")
                self._sleep(2.0)
                continue

            if status >= 400:
                raise DeepSeekApiError(f"DeepSeek API returned {status}: {resp.text[:500]}")

            return resp
