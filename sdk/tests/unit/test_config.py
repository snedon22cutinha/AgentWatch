import logging

import pytest

from agentwatch import AgentWatch, AgentWatchConfigError
from agentwatch.config import build_config


def test_explicit_values_and_ingest_url():
    cfg = build_config(api_key="k", endpoint="http://localhost:8000/", project="p", environment="e")
    assert cfg.endpoint == "http://localhost:8000"  # trailing slash stripped
    assert cfg.ingest_url == "http://localhost:8000/api/v1/ingest/batch"
    assert (cfg.project, cfg.environment, cfg.enabled) == ("p", "e", True)


def test_environment_variable_fallbacks(monkeypatch):
    monkeypatch.setenv("AGENTWATCH_API_KEY", "env-key")
    monkeypatch.setenv("AGENTWATCH_ENDPOINT", "https://aw.example.com")
    monkeypatch.setenv("AGENTWATCH_PROJECT", "proj")
    monkeypatch.setenv("AGENTWATCH_ENVIRONMENT", "staging")
    cfg = build_config()
    assert cfg.api_key == "env-key" and cfg.endpoint == "https://aw.example.com"
    assert cfg.project == "proj" and cfg.environment == "staging"


def test_explicit_arguments_beat_environment(monkeypatch):
    monkeypatch.setenv("AGENTWATCH_API_KEY", "env-key")
    monkeypatch.setenv("AGENTWATCH_ENDPOINT", "http://env:1")
    cfg = build_config(api_key="arg-key", endpoint="http://arg:2")
    assert cfg.api_key == "arg-key" and cfg.endpoint == "http://arg:2"


def test_missing_credentials_reports_every_problem():
    with pytest.raises(AgentWatchConfigError) as exc:
        build_config()
    msg = str(exc.value)
    assert "api_key is required" in msg and "AGENTWATCH_API_KEY" in msg
    assert "endpoint is required" in msg and "AGENTWATCH_ENDPOINT" in msg


def test_config_error_is_a_value_error():
    with pytest.raises(ValueError):
        build_config()


def test_disabled_needs_no_credentials():
    assert build_config(enabled=False).enabled is False


@pytest.mark.parametrize("value", ["false", "0", "no", "OFF"])
def test_enabled_env_switch(monkeypatch, value):
    monkeypatch.setenv("AGENTWATCH_ENABLED", value)
    assert build_config().enabled is False


def test_non_http_exporters_need_no_credentials():
    assert build_config(needs_http=False).api_key is None
    AgentWatch(exporter="console").shutdown()


@pytest.mark.parametrize(
    "endpoint", ["localhost:8000", "ftp://x.com", "http://", "not a url", "//x"]
)
def test_bad_endpoint_rejected(endpoint):
    with pytest.raises(AgentWatchConfigError, match="endpoint must be an http"):
        build_config(api_key="k", endpoint=endpoint)


@pytest.mark.parametrize(
    "kwargs",
    [
        {"timeout": 0},
        {"timeout": -1},
        {"timeout": "5"},
        {"max_retries": -1},
        {"retry_backoff": -0.1},
        {"flush_interval": 0},
        {"max_batch_size": 0},
        {"max_queue_size": 0},
        {"max_payload_chars": 0},
        {"shutdown_timeout": -1},
        {"sample_rate": 1.5},
        {"sample_rate": -0.1},
        {"sample_rate": "x"},
        {"timeout": True},
    ],
)
def test_bad_numbers_rejected(kwargs):
    with pytest.raises(AgentWatchConfigError):
        build_config(api_key="k", endpoint="http://localhost:1", **kwargs)


def test_zero_retries_allowed():
    assert build_config(api_key="k", endpoint="http://localhost:1", max_retries=0).max_retries == 0


@pytest.mark.parametrize("key", ["has space", "new\nline", "ta\tb"])
def test_api_key_with_whitespace_rejected(key):
    with pytest.raises(AgentWatchConfigError, match="whitespace"):
        build_config(api_key=key, endpoint="http://localhost:1")


def test_api_key_is_stripped_and_hidden_from_repr():
    cfg = build_config(api_key="  secret-key-123  ", endpoint="http://localhost:1")
    assert cfg.api_key == "secret-key-123"
    assert "secret-key-123" not in repr(cfg)
    w = AgentWatch(api_key="secret-key-123", endpoint="http://localhost:1")
    assert "secret-key-123" not in repr(w) and "secret-key-123" not in str(w.config)
    w.shutdown()


def test_plain_http_to_remote_host_warns(caplog):
    with caplog.at_level(logging.WARNING, logger="agentwatch"):
        build_config(api_key="k", endpoint="http://aw.example.com")
        assert "plain http" in caplog.text
        caplog.clear()
        build_config(api_key="k", endpoint="http://localhost:8000")
        build_config(api_key="k", endpoint="https://aw.example.com")
        assert "plain http" not in caplog.text


def test_invalid_exporter_values():
    with pytest.raises(AgentWatchConfigError, match="exporter"):
        AgentWatch(api_key="k", endpoint="http://localhost:1", exporter="carrier-pigeon")
    with pytest.raises(AgentWatchConfigError, match="send"):
        AgentWatch(exporter=object())  # type: ignore[arg-type]


def test_unknown_keyword_is_a_plain_type_error():
    with pytest.raises(TypeError):
        AgentWatch(api_key="k", endpoint="http://localhost:1", bogus=1)  # type: ignore[call-arg]
