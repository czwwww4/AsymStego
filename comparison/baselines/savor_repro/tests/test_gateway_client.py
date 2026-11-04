import json
import sys
import types

import gateway_client


def _resp(status=200, content="hello", finish="stop"):
    r = types.SimpleNamespace()
    r.status_code = status
    r.json = lambda: {"choices": [{"message": {"content": content},
                                    "finish_reason": finish}]}
    r.text = "body"
    return r


def test_chat_success(monkeypatch):
    calls = []
    def fake_post(url, json=None, timeout=None, headers=None):
        calls.append(json)
        return _resp(content="PONG")
    monkeypatch.setattr(gateway_client.requests, "post", fake_post)
    out = gateway_client.chat("m", [{"role": "user", "content": "x"}])
    assert out["text"] == "PONG" and out["filtered"] is False
    assert calls[0]["temperature"] == 0.0 and calls[0]["model"] == "m"


def test_chat_empty_content_is_filtered_after_retry(monkeypatch):
    n = {"n": 0}
    def fake_post(url, **kw):
        n["n"] += 1
        return _resp(content="")
    monkeypatch.setattr(gateway_client.requests, "post", fake_post)
    monkeypatch.setattr(gateway_client.time, "sleep", lambda s: None)
    out = gateway_client.chat("m", [{"role": "user", "content": "x"}])
    assert out["filtered"] is True and n["n"] == 2  # 原次+重试1次


def test_chat_retries_5xx_then_ok(monkeypatch):
    seq = [_resp(status=500), _resp(status=429), _resp(content="ok")]
    monkeypatch.setattr(gateway_client.requests, "post", lambda url, **kw: seq.pop(0))
    monkeypatch.setattr(gateway_client.time, "sleep", lambda s: None)
    out = gateway_client.chat("m", [{"role": "user", "content": "x"}])
    assert out["text"] == "ok"


def test_chat_raises_after_retries_exhausted(monkeypatch):
    import pytest
    monkeypatch.setattr(gateway_client.requests, "post",
                        lambda url, **kw: _resp(status=500))
    monkeypatch.setattr(gateway_client.time, "sleep", lambda s: None)
    with pytest.raises(gateway_client.GatewayError):
        gateway_client.chat("m", [{"role": "user", "content": "x"}], retries=2)


def test_load_api_key_env_precedence(monkeypatch):
    monkeypatch.setenv("SAVOR_API_KEY", "sk-test-1")
    assert gateway_client.load_api_key() == "sk-test-1"
    monkeypatch.delenv("SAVOR_API_KEY")
    monkeypatch.setenv("LF_API_KEY", "sk-test-2")
    assert gateway_client.load_api_key() == "sk-test-2"
