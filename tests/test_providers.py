import pytest

from app import config, providers
from app.providers import AllProvidersFailed, LLMError, Router


class FakeResp:
    def __init__(self, code, js, headers=None):
        self.status_code, self._js, self.headers, self.text = code, js, headers or {}, str(js)

    def json(self):
        return self._js


def test_anthropic_request_shape(monkeypatch):
    seen = {}

    def post(url, headers=None, json=None, timeout=None):
        seen.update(url=url, headers=headers, json=json)
        return FakeResp(200, {"content": [{"type": "text", "text": "oi"}], "usage": {"input_tokens": 3, "output_tokens": 2}})
    monkeypatch.setattr(providers.requests, "post", post)
    cfg = {"api_key": "sk-ant-XXXXXXXXXXXX", "model": "m", "base_url": "https://api.anthropic.com/v1", "vision": "auto"}
    text, a, b = providers.call_provider("claude", cfg, "SYS", "USER", [b"\x89PNG\r\n\x1a\nxxxx"])
    assert text == "oi" and (a, b) == (3, 2)
    assert seen["url"].endswith("/messages") and seen["headers"]["x-api-key"] == "sk-ant-XXXXXXXXXXXX"
    assert seen["json"]["system"] == "SYS"
    assert seen["json"]["messages"][0]["content"][0]["type"] == "image"


def test_gemini_request_shape(monkeypatch):
    seen = {}

    def post(url, headers=None, json=None, timeout=None):
        seen.update(url=url, headers=headers, json=json)
        return FakeResp(200, {"candidates": [{"content": {"parts": [{"text": "ola"}]}}], "usageMetadata": {"promptTokenCount": 4, "candidatesTokenCount": 1}})
    monkeypatch.setattr(providers.requests, "post", post)
    cfg = {"api_key": "AIzaSyFAKEFAKEFAKEFAKE", "model": "gemini-x", "base_url": "https://generativelanguage.googleapis.com/v1beta", "vision": "auto"}
    text, _, _ = providers.call_provider("gemini", cfg, "SYS", "USER", [b"\xff\xd8\xff\xe0"])
    assert text == "ola"
    assert seen["url"].endswith("/models/gemini-x:generateContent")
    assert "key=" not in seen["url"] and seen["headers"]["x-goog-api-key"].startswith("AIza")   # chave não vai na URL
    assert seen["json"]["contents"][0]["parts"][1]["inline_data"]["mime_type"] == "image/jpeg"


def test_error_mapping_and_key_scrubbing(monkeypatch):
    monkeypatch.setattr(providers.requests, "post", lambda *a, **k: FakeResp(401, {"error": {"message": "bad key sk-SECRETSECRETSECRET"}}))
    cfg = {"api_key": "sk-SECRETSECRETSECRET", "model": "m", "base_url": "https://api.openai.com/v1", "vision": "auto"}
    with pytest.raises(LLMError) as e:
        providers.call_provider("openai", cfg, "s", "u")
    assert e.value.kind == "auth" and "SECRET" not in str(e.value)


def test_retry_on_500_then_ok(monkeypatch):
    calls = {"n": 0}

    def post(*a, **k):
        calls["n"] += 1
        return FakeResp(503, {"error": "x"}) if calls["n"] < 2 else FakeResp(200, {"choices": [{"message": {"content": "ok"}}]})
    monkeypatch.setattr(providers.requests, "post", post)
    monkeypatch.setattr(providers, "_sleep", lambda s: None)
    cfg = {"api_key": "k" * 20, "model": "m", "base_url": "http://x/v1", "vision": "auto"}
    assert providers.call_provider("groq", cfg, "s", "u")[0] == "ok" and calls["n"] == 2


def test_fallback_to_next_provider(env, monkeypatch):
    from conftest import MockLLM
    bad = MockLLM(); bad.mode = "500"
    config.update({"primary": "groq", "providers": {
        "groq": {"enabled": True, "api_key": "gsk_fakefakefakefake", "base_url": bad.url, "model": "x"},
        "local": {"enabled": True, "base_url": env.url}}, "fallback_order": ["local"]})
    r = Router(allowed=["groq", "local"])
    import app.providers as P
    monkeypatch.setattr(P, "_sleep", lambda s: None)
    text = r.complete("RESOLVEDOR", "oi")
    assert r.last_provider == "local" and text
    assert len(bad.calls) >= 1
    bad.srv.shutdown()


def test_paid_blocked_until_allowed(env):
    config.update({"primary": "claude", "providers": {"claude": {"enabled": True, "api_key": "sk-ant-fakefakefake"}}, "allow_paid": False})
    with pytest.raises(AllProvidersFailed) as e:
        Router(allowed=["claude"]).complete("s", "u")
    assert e.value.failures[0][1] == "paid"


def test_only_consented_providers_are_used(env):
    with pytest.raises(AllProvidersFailed):
        Router(allowed=["groq"]).complete("s", "u")     # 'local' não foi autorizado
    assert env.calls == []


def test_limits(env):
    config.update({"limits": {"requests_per_doc": 2}})
    r = Router(allowed=["local"], budget={"used": 0})
    r.complete("s", "u"); r.complete("s", "u")
    with pytest.raises(AllProvidersFailed) as e:
        r.complete("s", "u")
    assert e.value.failures[-1][1] == "limit"
    assert len(env.calls) == 2


def test_vision_skipped_when_unsupported(env):
    r = Router(allowed=["local"])
    with pytest.raises(AllProvidersFailed) as e:
        r.complete("s", "u", images=[b"\x89PNG\r\n\x1a\n"])      # mock-model não lê imagens
    assert e.value.failures[0][1] == "vision" and env.calls == []
    config.update({"providers": {"local": {"vision": "yes"}}})
    assert r.complete("s", "u", images=[b"\x89PNG\r\n\x1a\n"])
