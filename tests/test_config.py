import pytest

from foundry_shim.config import ConfigError, Settings

BASE = {
    "FOUNDRY_PROJECT_ENDPOINT": "https://r.services.ai.azure.com/api/projects/p",
    "FOUNDRY_AGENT_NAME": "my-agent",
    "SHIM_API_KEY": "secret-key",
}


def test_from_env_minimal():
    s = Settings.from_env(BASE)
    assert s.project_endpoint.endswith("/projects/p")
    assert s.agent_name == "my-agent"
    assert s.bind_host == "127.0.0.1"
    assert s.bind_port == 8080
    assert s.api_key == "secret-key"


def test_missing_endpoint():
    with pytest.raises(ConfigError):
        Settings.from_env({"SHIM_API_KEY": "x", "FOUNDRY_AGENT_NAME": "a"})


def test_requires_agent_name_or_map():
    with pytest.raises(ConfigError):
        Settings.from_env(
            {
                "FOUNDRY_PROJECT_ENDPOINT": BASE["FOUNDRY_PROJECT_ENDPOINT"],
                "SHIM_API_KEY": "x",
            }
        )


def test_requires_key_or_trust():
    with pytest.raises(ConfigError):
        Settings.from_env(
            {
                "FOUNDRY_PROJECT_ENDPOINT": BASE["FOUNDRY_PROJECT_ENDPOINT"],
                "FOUNDRY_AGENT_NAME": "a",
            }
        )


def test_trust_loopback_without_key():
    s = Settings.from_env(
        {
            "FOUNDRY_PROJECT_ENDPOINT": BASE["FOUNDRY_PROJECT_ENDPOINT"],
            "FOUNDRY_AGENT_NAME": "a",
            "SHIM_TRUST_LOOPBACK": "true",
        }
    )
    assert s.api_key is None
    assert s.trust_loopback is True
    assert s.is_authorized(None) is True


def test_agent_map_parsing():
    s = Settings.from_env({**BASE, "FOUNDRY_AGENT_MAP": '{"fast":"fast-agent"}'})
    assert s.agent_map == {"fast": "fast-agent"}


def test_agent_map_invalid_json():
    with pytest.raises(ConfigError):
        Settings.from_env({**BASE, "FOUNDRY_AGENT_MAP": "{not json"})


def test_bind_parsing():
    s = Settings.from_env({**BASE, "SHIM_BIND": "0.0.0.0:9000"})
    assert s.bind_host == "0.0.0.0"
    assert s.bind_port == 9000


def test_bind_invalid():
    with pytest.raises(ConfigError):
        Settings.from_env({**BASE, "SHIM_BIND": "no-port"})


def test_is_authorized_bearer():
    s = Settings.from_env(BASE)
    assert s.is_authorized("Bearer secret-key") is True
    assert s.is_authorized("secret-key") is True
    assert s.is_authorized("Bearer wrong") is False
    assert s.is_authorized(None) is False
