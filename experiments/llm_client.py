"""A minimal client for Groq's OpenAI-compatible chat API (standard library only).

The API key is read from the GROQ_API_KEY environment variable. It is never
written to disk or logged.

Free-tier limits are small (a few requests per minute, a few thousand tokens
per minute), so rate-limit errors (HTTP 429) are expected. The client waits
and retries them, and records every API error so that API problems can be
reported separately from task failures.
"""
import json
import logging
import os
import re
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from typing import Callable

log = logging.getLogger("miniveri")

API_URL = "https://api.groq.com/openai/v1"
API_KEY_ENV = "GROQ_API_KEY"
DEFAULT_MODEL = "openai/gpt-oss-20b"
REQUEST_TIMEOUT_SECONDS = 120
RETRY_STATUSES = {429, 500, 502, 503, 504}
MAX_WAIT_SECONDS = 90


class ApiError(Exception):
    """The API could not be used (missing key, bad request, too many retries).

    `status` is the HTTP status (0 if there was no response) and `code` is the
    API's own error code, e.g. "tool_use_failed" when the model produced a tool
    call that the server could not read.
    """

    def __init__(self, message: str, status: int = 0, code: str | None = None):
        super().__init__(message)
        self.status = status
        self.code = code

    @property
    def is_bad_tool_call(self) -> bool:
        """True if the model, not the API, caused the error (invalid tool call)."""
        return self.status == 400 and (
            self.code == "tool_use_failed" or "tool call" in str(self).lower())


def redact(text: str) -> str:
    """Remove account identifiers (e.g. org_abc123) from API messages before saving them."""
    return re.sub(r"\borg_[A-Za-z0-9]+", "org_[redacted]", text)


@dataclass
class HttpResponse:
    status: int
    payload: dict
    retry_after: float | None = None


def http_send(method: str, url: str, api_key: str, body: dict | None) -> HttpResponse:
    """Send one HTTP request and return the decoded JSON response."""
    data = json.dumps(body).encode("utf-8") if body is not None else None
    request = urllib.request.Request(url, data=data, method=method, headers={
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
        "User-Agent": "miniveri-agent/0.1",  # the default Python agent is sometimes blocked
    })
    try:
        with urllib.request.urlopen(request, timeout=REQUEST_TIMEOUT_SECONDS) as response:
            return HttpResponse(response.status, json.loads(response.read()))
    except urllib.error.HTTPError as error:
        try:
            payload = json.loads(error.read())
        except ValueError:
            payload = {"error": {"message": error.reason}}
        retry_after = error.headers.get("retry-after") if error.headers else None
        return HttpResponse(error.code, payload, float(retry_after) if retry_after else None)
    except urllib.error.URLError as error:
        return HttpResponse(0, {"error": {"message": f"network error: {error.reason}"}})


@dataclass
class GroqClient:
    model: str = DEFAULT_MODEL
    temperature: float = 0.0
    max_retries: int = 6
    api_key: str | None = None
    send: Callable[..., HttpResponse] = http_send
    sleep: Callable[[float], None] = time.sleep
    errors: list[dict] = field(default_factory=list)  # every API error seen, for transcripts
    usage: list[dict] = field(default_factory=list)   # token usage per successful call

    def __post_init__(self):
        self.api_key = self.api_key or os.environ.get(API_KEY_ENV)
        if not self.api_key:
            raise ApiError(f"set the {API_KEY_ENV} environment variable to your Groq API key")

    def _request(self, method: str, path: str, body: dict | None = None) -> dict:
        for attempt in range(self.max_retries + 1):
            response = self.send(method, API_URL + path, self.api_key, body)
            if response.status == 200:
                return response.payload
            error = response.payload.get("error", {})
            message = redact(str(error.get("message", "unknown error")))
            code = error.get("code")
            self.errors.append({"status": response.status, "code": code, "message": message,
                                "attempt": attempt + 1})
            if response.status not in RETRY_STATUSES or attempt == self.max_retries:
                raise ApiError(f"HTTP {response.status}: {message}", response.status, code)
            wait = response.retry_after or min(2 ** (attempt + 1), MAX_WAIT_SECONDS)
            wait = min(wait, MAX_WAIT_SECONDS)
            log.warning("API returned %s, waiting %.0f s before retrying", response.status, wait)
            self.sleep(wait)
        raise ApiError("unreachable")  # pragma: no cover

    def complete(self, messages: list[dict], max_tokens: int = 4000,
                 tools: list[dict] | None = None) -> dict:
        """Send the conversation and return the model's reply message.

        If `tools` are given, the reply may contain "tool_calls" instead of text.
        """
        body = {
            "model": self.model,
            "messages": messages,
            "temperature": self.temperature,
            "max_tokens": max_tokens,
        }
        if tools:
            body["tools"] = tools
            body["tool_choice"] = "auto"
        payload = self._request("POST", "/chat/completions", body)
        try:
            message = payload["choices"][0]["message"]
        except (KeyError, IndexError) as error:
            raise ApiError(f"unexpected response format: {payload}") from error
        self.usage.append(payload.get("usage", {}))
        return message

    def chat(self, messages: list[dict], max_tokens: int = 4000) -> str:
        """Send the conversation and return the text of the model's reply."""
        return self.complete(messages, max_tokens).get("content") or ""

    def list_models(self) -> list[str]:
        payload = self._request("GET", "/models")
        return sorted(model["id"] for model in payload.get("data", []))
