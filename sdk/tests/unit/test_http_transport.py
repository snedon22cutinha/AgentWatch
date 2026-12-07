import ssl

import certifi
import pytest

from agentwatch.config import build_config
from agentwatch.exporters.http import HttpTransport, _resolve_proxy, _resolve_verify


def cfg(endpoint="https://aw.example.com"):
    return build_config(api_key="k", endpoint=endpoint)


@pytest.fixture(autouse=True)
def _no_proxy_env(monkeypatch):
    for name in (
        "HTTP_PROXY",
        "HTTPS_PROXY",
        "NO_PROXY",
        "http_proxy",
        "https_proxy",
        "no_proxy",
        "ALL_PROXY",
        "all_proxy",
        "SSL_CERT_FILE",
        "SSL_CERT_DIR",
    ):
        monkeypatch.delenv(name, raising=False)


def test_proxy_from_environment_is_resolved_once_at_construction(monkeypatch):
    monkeypatch.setenv("HTTPS_PROXY", "http://proxy.internal:3128")
    transport = HttpTransport(cfg())
    assert transport._proxy == "http://proxy.internal:3128"
    monkeypatch.delenv("HTTPS_PROXY")
    assert transport._proxy == "http://proxy.internal:3128"  # not looked up again later


def test_proxy_matches_endpoint_scheme(monkeypatch):
    monkeypatch.setenv("HTTPS_PROXY", "http://secure-proxy:1")
    monkeypatch.setenv("HTTP_PROXY", "http://plain-proxy:2")
    assert _resolve_proxy("https://aw.example.com") == "http://secure-proxy:1"
    assert _resolve_proxy("http://aw.example.com") == "http://plain-proxy:2"


def test_no_proxy_bypasses_proxy(monkeypatch):
    monkeypatch.setenv("HTTPS_PROXY", "http://proxy:1")
    monkeypatch.setenv("NO_PROXY", "aw.example.com")
    assert _resolve_proxy("https://aw.example.com") is None


def test_ssl_cert_file_is_honoured(monkeypatch):
    assert _resolve_verify() is True
    monkeypatch.setenv("SSL_CERT_FILE", certifi.where())
    assert isinstance(_resolve_verify(), ssl.SSLContext)


def test_bad_ssl_cert_file_falls_back_to_defaults(monkeypatch, caplog):
    monkeypatch.setenv("SSL_CERT_FILE", "/nonexistent/ca.pem")
    assert _resolve_verify() is True
