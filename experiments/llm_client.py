"""Small client for Groq's chat API (it's OpenAI-compatible). Standard library only.

The API key comes from the GROQ_API_KEY environment variable and is never
saved anywhere.

The free tier only allows a few requests / tokens per minute, so we get
a lot of 429 "rate limit" errors. Those get retried after a wait. Every error
is kept in client.errors so the transcripts can show API problems separately
from the model's own mistakes.
"""
import json
import logging
import os
import re
import time
import urllib.error
import urllib.request

log = logging.getLogger("miniveri")

API_URL = "https://api.groq.com/openai/v1"
API_KEY_ENV = "GROQ_API_KEY"
DEFAULT_MODEL = "openai/gpt-oss-20b"
RETRY_STATUSES = [429, 500, 502, 503, 504]
MAX_WAIT_SECONDS = 90


class ApiError(Exception):
    def __init__(self, message, status=0, code=None):
        super().__init__(message)
        self.status = status  # HTTP status, 0 if we never got a response
        self.code = code      # Groq's error code, e.g. "tool_use_failed"

    @property
    def is_bad_tool_call(self):
        # the model wrote a tool call the server couldn't parse - that's the
        # model's mistake, not a problem with the API itself
        return self.status == 400 and (
            self.code == "tool_use_failed" or "tool call" in str(self).lower())


def redact(text):
    # Groq's error messages include the account's org id, don't save that
    return re.sub(r"\borg_[A-Za-z0-9]+", "org_[redacted]", text)


def send_request(method, url, api_key, body):
    """Send one request. Returns (status, json payload, retry-after seconds or None)."""
    data = json.dumps(body).encode("utf-8") if body is not None else None
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
        "User-Agent": "miniveri-agent/0.1",  # Python's default user agent sometimes gets blocked
    }
    request = urllib.request.Request(url, data=data, method=method, headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=120) as response:
            return response.status, json.loads(response.read()), None
    except urllib.error.HTTPError as e:
        try:
            payload = json.loads(e.read())
        except ValueError:
            payload = {"error": {"message": e.reason}}
        retry_after = e.headers.get("retry-after") if e.headers else None
        return e.code, payload, float(retry_after) if retry_after else None
    except urllib.error.URLError as e:
        return 0, {"error": {"message": f"network error: {e.reason}"}}, None


class GroqClient:
    def __init__(self, model=DEFAULT_MODEL, temperature=0.0, max_retries=6, api_key=None):
        self.model = model
        self.temperature = temperature
        self.max_retries = max_retries
        self.api_key = api_key or os.environ.get(API_KEY_ENV)
        if not self.api_key:
            raise ApiError(f"set the {API_KEY_ENV} environment variable to your Groq API key")
        self.errors = []  # every error response we got
        self.usage = []   # token usage of each successful call

    def request(self, method, path, body=None):
        attempt = 0
        while True:
            attempt += 1
            status, payload, retry_after = send_request(method, API_URL + path,
                                                        self.api_key, body)
            if status == 200:
                return payload

            error = payload.get("error", {})
            message = redact(str(error.get("message", "unknown error")))
            code = error.get("code")
            self.errors.append({"status": status, "code": code, "message": message,
                                "attempt": attempt})

            if status not in RETRY_STATUSES or attempt > self.max_retries:
                raise ApiError(f"HTTP {status}: {message}", status, code)

            # use the server's retry-after if it gave one, otherwise back off 2, 4, 8... s
            wait = min(retry_after or 2 ** attempt, MAX_WAIT_SECONDS)
            log.warning("API returned %s, waiting %.0f s before retrying", status, wait)
            time.sleep(wait)

    def complete(self, messages, max_tokens=4000, tools=None):
        """Send the conversation, return the reply message (a dict).

        With tools, the reply can have "tool_calls" instead of text content.
        """
        body = {"model": self.model, "messages": messages,
                "temperature": self.temperature, "max_tokens": max_tokens}
        if tools:
            body["tools"] = tools
            body["tool_choice"] = "auto"

        payload = self.request("POST", "/chat/completions", body)
        try:
            message = payload["choices"][0]["message"]
        except (KeyError, IndexError):
            raise ApiError(f"unexpected response format: {payload}")
        self.usage.append(payload.get("usage", {}))
        return message

    def chat(self, messages, max_tokens=4000):
        """Like complete(), but just returns the reply text."""
        return self.complete(messages, max_tokens).get("content") or ""

    def list_models(self):
        payload = self.request("GET", "/models")
        return sorted(m["id"] for m in payload.get("data", []))
