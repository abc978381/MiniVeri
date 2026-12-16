"""Tests for the Groq client. No network: the HTTP call is replaced by a fake."""
import pytest

from experiments.llm_client import ApiError, GroqClient, HttpResponse, redact

OK = HttpResponse(200, {"choices": [{"message": {"content": "hello"}}],
                        "usage": {"total_tokens": 7}})


class FakeSend:
    """Returns the given responses in order and remembers each request."""

    def __init__(self, *responses):
        self.responses = list(responses)
        self.requests = []

    def __call__(self, method, url, api_key, body):
        self.requests.append((method, url, api_key, body))
        return self.responses.pop(0)


def make_client(send, **kwargs):
    waits = []
    client = GroqClient(api_key="test-key", send=send, sleep=waits.append, **kwargs)
    return client, waits


def test_missing_key_is_reported(monkeypatch):
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    with pytest.raises(ApiError, match="GROQ_API_KEY"):
        GroqClient()


def test_key_is_read_from_environment(monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "from-env")
    assert GroqClient().api_key == "from-env"


def test_chat_returns_reply_and_sends_model_settings():
    send = FakeSend(OK)
    client, _ = make_client(send, model="some-model", temperature=0.0)
    assert client.chat([{"role": "user", "content": "hi"}]) == "hello"
    method, url, key, body = send.requests[0]
    assert method == "POST" and url.endswith("/chat/completions") and key == "test-key"
    assert body["model"] == "some-model" and body["temperature"] == 0.0
    assert client.usage == [{"total_tokens": 7}]


def test_complete_sends_tools_and_returns_tool_calls():
    call = {"id": "c1", "type": "function",
            "function": {"name": "run", "arguments": "{}"}}
    send = FakeSend(HttpResponse(200, {"choices": [{"message": {
        "role": "assistant", "content": None, "tool_calls": [call]}}]}))
    client, _ = make_client(send)
    message = client.complete([], tools=[{"type": "function", "function": {"name": "run"}}])
    assert message["tool_calls"] == [call]
    body = send.requests[0][3]
    assert body["tools"][0]["function"]["name"] == "run" and body["tool_choice"] == "auto"


def test_chat_without_tools_sends_no_tool_fields():
    send = FakeSend(OK)
    client, _ = make_client(send)
    client.chat([])
    assert "tools" not in send.requests[0][3]


def test_rate_limit_is_retried_using_retry_after():
    limited = HttpResponse(429, {"error": {"message": "slow down"}}, retry_after=3)
    client, waits = make_client(FakeSend(limited, OK))
    assert client.chat([]) == "hello"
    assert waits == [3]
    assert client.errors == [{"status": 429, "code": None, "message": "slow down",
                              "attempt": 1}]


def test_server_error_uses_exponential_backoff():
    error = HttpResponse(503, {"error": {"message": "busy"}})
    client, waits = make_client(FakeSend(error, error, OK))
    client.chat([])
    assert waits == [2, 4]


def test_gives_up_after_max_retries():
    limited = HttpResponse(429, {"error": {"message": "slow down"}})
    client, waits = make_client(FakeSend(*[limited] * 3), max_retries=2)
    with pytest.raises(ApiError, match="429"):
        client.chat([])
    assert len(waits) == 2 and len(client.errors) == 3


def test_bad_request_is_not_retried():
    client, waits = make_client(FakeSend(HttpResponse(400, {"error": {"message": "bad model"}})))
    with pytest.raises(ApiError, match="bad model"):
        client.chat([])
    assert waits == []


def test_list_models_sorts_ids():
    send = FakeSend(HttpResponse(200, {"data": [{"id": "b"}, {"id": "a"}]}))
    client, _ = make_client(send)
    assert client.list_models() == ["a", "b"]
    assert send.requests[0][0] == "GET"


def test_bad_tool_call_error_is_recognised():
    response = HttpResponse(400, {"error": {"message": "Failed to parse tool call arguments",
                                            "code": "tool_use_failed"}})
    client, _ = make_client(FakeSend(response))
    with pytest.raises(ApiError) as caught:
        client.chat([])
    assert caught.value.status == 400 and caught.value.is_bad_tool_call


def test_other_errors_are_not_bad_tool_calls():
    assert not ApiError("HTTP 429: slow down", 429).is_bad_tool_call
    assert not ApiError("HTTP 400: bad model", 400, "model_not_found").is_bad_tool_call


def test_account_ids_are_redacted_from_saved_errors():
    message = "Rate limit reached in organization `org_01abcXYZ` on tokens per minute"
    assert redact(message) == "Rate limit reached in organization `org_[redacted]` on tokens per minute"
    client, _ = make_client(FakeSend(HttpResponse(429, {"error": {"message": message}}), OK))
    client.chat([])
    assert "org_01abcXYZ" not in str(client.errors)
