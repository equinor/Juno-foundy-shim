import pytest
from fastapi.testclient import TestClient

from foundry_shim.app import create_app
from foundry_shim.config import Settings

BASE = {
    "FOUNDRY_PROJECT_ENDPOINT": "https://r.services.ai.azure.com/api/projects/p",
    "FOUNDRY_AGENT_NAME": "my-agent",
    "SHIM_API_KEY": "secret-key",
}

AUTH = {"Authorization": "Bearer secret-key"}


class FakeFoundryClient:
    def __init__(self):
        self.calls = []

    def create_response(self, payload):
        self.calls.append(("responses", payload))
        return {"object": "response", "echo": payload}

    def stream_response(self, payload):
        self.calls.append(("responses_stream", payload))
        yield b"event: response.created\n"
        yield b'data: {"x":1}\n\n'

    def create_chat_completion(self, payload):
        self.calls.append(("chat", payload))
        return {"object": "chat.completion", "echo": payload}

    def stream_chat_completion(self, payload):
        self.calls.append(("chat_stream", payload))
        yield b"data: {}\n\n"


@pytest.fixture
def app_client():
    settings = Settings.from_env(BASE)
    fake = FakeFoundryClient()
    app = create_app(settings, fake)
    return TestClient(app), fake


def test_healthz(app_client):
    client, _ = app_client
    r = client.get("/healthz")
    assert r.status_code == 200
    assert r.json()["status"] == "ok"


def test_responses_requires_auth(app_client):
    client, _ = app_client
    r = client.post("/v1/responses", json={"input": "hi"})
    assert r.status_code == 401


def test_responses_non_streaming(app_client):
    client, _ = app_client
    r = client.post("/v1/responses", json={"input": "hi"}, headers=AUTH)
    assert r.status_code == 200
    assert r.json()["echo"]["input"] == "hi"


def test_responses_streaming(app_client):
    client, fake = app_client
    r = client.post("/v1/responses", json={"input": "hi", "stream": True}, headers=AUTH)
    assert r.status_code == 200
    assert "text/event-stream" in r.headers["content-type"]
    assert b"response.created" in r.content
    assert fake.calls[0][0] == "responses_stream"


def test_chat_completions_enabled(app_client):
    client, _ = app_client
    r = client.post("/v1/chat/completions", json={"messages": []}, headers=AUTH)
    assert r.status_code == 200
    assert r.json()["object"] == "chat.completion"


def test_chat_completions_disabled():
    settings = Settings.from_env({**BASE, "SHIM_ENABLE_CHAT_COMPLETIONS": "false"})
    app = create_app(settings, FakeFoundryClient())
    client = TestClient(app)
    r = client.post("/v1/chat/completions", json={"messages": []}, headers=AUTH)
    assert r.status_code == 404


def test_invalid_json(app_client):
    client, _ = app_client
    r = client.post(
        "/v1/responses",
        content="not json",
        headers={**AUTH, "Content-Type": "application/json"},
    )
    assert r.status_code == 400
