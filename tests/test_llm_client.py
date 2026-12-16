"""Tests for the Groq client. No network - send_request is replaced by a fake."""
import pytest

from experiments import llm_client
from experiments.llm_client import ApiError, GroqClient, redact

OK = (200, {"choices": [{"message": {"content": "hello"}}], "usage": {"total_tokens": 7}}, None)


@pytest.fixture
def fake_api(monkeypatch):
    """Lets a test choose the responses. Returns (responses list, sent requests, waits)."""
    responses, sent, waits = [], [], []

    def fake_send(method, url, api_key, body):
        sent.append((method, url, api_key, body))
        return responses.pop(0)

    monkeypatch.setattr(llm_client, "send_request", fake_send)
    monkeypatch.setattr(llm_client.time, "sleep", waits.append)
    return responses, sent, waits


def error(status, message, code=None, retry_after=None):
    return status, {"error": {"message": message, "code": code}}, retry_after


def test_missing_key(monkeypatch):
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    with pytest.raises(ApiError, match="GROQ_API_KEY"):
        GroqClient()


def test_key_from_environment(monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "from-env")
    assert GroqClient().api_key == "from-env"


def test_chat(fake_api):
    responses, sent, _ = fake_api
    responses.append(OK)
    client = GroqClient(model="some-model", api_key="test-key")

    assert client.chat([{"role": "user", "content": "hi"}]) == "hello"

    method, url, key, body = sent[0]
    assert method == "POST" and url.endswith("/chat/completions") and key == "test-key"
    assert body["model"] == "some-model" and body["temperature"] == 0.0
    assert "tools" not in body
    assert client.usage == [{"total_tokens": 7}]


def test_complete_with_tools(fake_api):
    responses, sent, _ = fake_api
    call = {"id": "c1", "type": "function", "function": {"name": "run", "arguments": "{}"}}
    responses.append((200, {"choices": [{"message": {"content": None, "tool_calls": [call]}}]},
                      None))
    client = GroqClient(api_key="k")

    message = client.complete([], tools=[{"type": "function", "function": {"name": "run"}}])

    assert message["tool_calls"] == [call]
    assert sent[0][3]["tool_choice"] == "auto"


def test_rate_limit_waits_for_retry_after(fake_api):
    responses, _, waits = fake_api
    responses += [error(429, "slow down", retry_after=3), OK]
    client = GroqClient(api_key="k")

    assert client.chat([]) == "hello"
    assert waits == [3]
    assert client.errors == [{"status": 429, "code": None, "message": "slow down",
                              "attempt": 1}]


def test_server_errors_back_off(fake_api):
    responses, _, waits = fake_api
    responses += [error(503, "busy"), error(503, "busy"), OK]
    GroqClient(api_key="k").chat([])
    assert waits == [2, 4]


def test_gives_up_after_max_retries(fake_api):
    responses, _, waits = fake_api
    responses += [error(429, "slow down")] * 3
    client = GroqClient(api_key="k", max_retries=2)
    with pytest.raises(ApiError, match="429"):
        client.chat([])
    assert len(waits) == 2
    assert len(client.errors) == 3


def test_bad_request_is_not_retried(fake_api):
    responses, _, waits = fake_api
    responses.append(error(400, "bad model"))
    with pytest.raises(ApiError, match="bad model"):
        GroqClient(api_key="k").chat([])
    assert waits == []


def test_list_models(fake_api):
    responses, sent, _ = fake_api
    responses.append((200, {"data": [{"id": "b"}, {"id": "a"}]}, None))
    assert GroqClient(api_key="k").list_models() == ["a", "b"]
    assert sent[0][0] == "GET"


def test_bad_tool_call_detection(fake_api):
    responses, _, _ = fake_api
    responses.append(error(400, "Failed to parse tool call arguments", "tool_use_failed"))
    with pytest.raises(ApiError) as caught:
        GroqClient(api_key="k").chat([])
    assert caught.value.status == 400
    assert caught.value.is_bad_tool_call

    assert not ApiError("HTTP 429: slow down", 429).is_bad_tool_call
    assert not ApiError("HTTP 400: bad model", 400, "model_not_found").is_bad_tool_call


def test_org_id_is_redacted(fake_api):
    message = "Rate limit reached in organization `org_01abcXYZ` on tokens per minute"
    assert redact(message) == ("Rate limit reached in organization `org_[redacted]` "
                               "on tokens per minute")

    responses, _, _ = fake_api
    responses += [error(429, message), OK]
    client = GroqClient(api_key="k")
    client.chat([])
    assert "org_01abcXYZ" not in str(client.errors)
