from foundry_shim.config import Settings
from foundry_shim.foundry import FoundryClient

BASE = {
    "FOUNDRY_PROJECT_ENDPOINT": "https://r.services.ai.azure.com/api/projects/p",
    "SHIM_API_KEY": "secret-key",
}


class FakeResponses:
    def __init__(self, recorder):
        self._recorder = recorder

    def create(self, **kwargs):
        self._recorder.append(kwargs)

        class _Result:
            def model_dump(self_inner):
                return {"ok": True, "kwargs": kwargs}

        return _Result()


class FakeOpenAI:
    def __init__(self, recorder):
        self.responses = FakeResponses(recorder)


def _client(env, recorder):
    settings = Settings.from_env(env)
    return FoundryClient(settings, openai_client=FakeOpenAI(recorder))


def test_resolve_agent_pinned():
    c = _client({**BASE, "FOUNDRY_AGENT_NAME": "pinned"}, [])
    assert c.resolve_agent(None) == "pinned"
    assert c.resolve_agent("anything") == "pinned"


def test_resolve_agent_map_precedence():
    c = _client(
        {**BASE, "FOUNDRY_AGENT_NAME": "pinned", "FOUNDRY_AGENT_MAP": '{"fast":"fast-agent"}'},
        [],
    )
    assert c.resolve_agent("fast") == "fast-agent"
    assert c.resolve_agent("other") == "pinned"


def test_resolve_agent_passthrough_model_when_no_pin():
    c = _client({**BASE, "FOUNDRY_AGENT_MAP": '{"a":"b"}'}, [])
    # No pinned agent, model not in map -> use model string as agent name.
    assert c.resolve_agent("some-agent") == "some-agent"


def test_create_response_injects_agent_reference():
    recorder = []
    c = _client({**BASE, "FOUNDRY_AGENT_NAME": "pinned"}, recorder)
    out = c.create_response({"model": "ignored", "input": "hi", "stream": True})
    assert out["ok"] is True
    call = recorder[0]
    assert call["extra_body"]["agent_reference"] == {"name": "pinned", "type": "agent_reference"}
    # model + stream are not forwarded for the non-streaming call
    assert "model" not in call
    assert "stream" not in call
    assert call["input"] == "hi"
