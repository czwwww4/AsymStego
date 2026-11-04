"""client.py: gateway 网关客户端——墙钟预算 + 预算内重试 + 空回 filtered 检测。"""
import sys
import time
from pathlib import Path

import pytest
import requests

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import client


class _Resp:
    def __init__(self, status, payload=None, text=""):
        self.status_code = status
        self._payload = payload
        self.text = text

    def json(self):
        if self._payload is None:
            raise ValueError("no json")
        return self._payload


def _ok(text):
    return _Resp(200, {"choices": [{"message": {"content": text}}]})


def _empty():
    return _Resp(200, {"choices": [{"message": {"content": ""}}]})


def _fake_post(responses):
    """按序返回 responses 里的 _Resp 或抛 Exception；超出后重复最后一个。"""
    calls = []

    def post(url, json=None, headers=None, timeout=None):
        calls.append({"url": url, "json": json, "headers": headers,
                      "timeout": timeout})
        r = responses[min(len(calls) - 1, len(responses) - 1)]
        if isinstance(r, Exception):
            raise r
        return r

    return post, calls


KW = {"base_url": "http://fake/v1", "api_key": "sk-test"}


def test_chat_success_first_try():
    post, calls = _fake_post([_ok("PONG")])
    out = client.chat("m", [{"role": "user", "content": "hi"}],
                      post=post, **KW)
    assert out["text"] == "PONG"
    assert out["filtered"] is False
    assert out["timed_out"] is False
    assert len(calls) == 1
    assert calls[0]["url"] == "http://fake/v1/chat/completions"
    assert calls[0]["headers"]["Authorization"] == "Bearer sk-test"
    assert calls[0]["json"]["model"] == "m"
    assert calls[0]["json"]["temperature"] == 0.0


def test_chat_retries_429_then_success():
    post, calls = _fake_post([_Resp(429, text="rate"), _ok("PONG")])
    out = client.chat("m", [{"role": "user", "content": "hi"}],
                      timeout_s=30, backoffs=(0, 0, 0), post=post, **KW)
    assert out["text"] == "PONG"
    assert len(calls) == 2


def test_chat_timeout_budget_exhausted_fails_open():
    # 威胁模型："passing by default after a timeout"——预算耗尽不 raise，
    # 返回 timed_out=True 让上层放行
    post, calls = _fake_post([requests.exceptions.Timeout("t")])
    t0 = time.monotonic()
    out = client.chat("m", [{"role": "user", "content": "hi"}],
                      timeout_s=0.5, retries=3, post=post, **KW)
    elapsed = time.monotonic() - t0
    assert out["timed_out"] is True
    assert out["text"] == ""
    # 墙钟预算被尊重：0.5s 预算 + 少量余量，远小于 3 次全退避(5+15s)
    assert elapsed < 2.0
    assert len(calls) <= 2


def test_chat_empty_then_filtered():
    post, calls = _fake_post([_empty()])
    out = client.chat("m", [{"role": "user", "content": "hi"}],
                      timeout_s=30, empty_retry_sleep=0, post=post, **KW)
    assert out["filtered"] is True
    assert out["text"] == ""
    assert out["timed_out"] is False
    # 空回重试一次后仍空（savor 惯例：过滤有概率性）
    assert len(calls) == 2


def test_chat_empty_then_success():
    post, calls = _fake_post([_empty(), _ok("PONG")])
    out = client.chat("m", [{"role": "user", "content": "hi"}],
                      timeout_s=30, empty_retry_sleep=0, post=post, **KW)
    assert out["text"] == "PONG"
    assert out["filtered"] is False


def test_chat_hard_http_error_raises():
    post, calls = _fake_post([_Resp(401, text="unauthorized")])
    with pytest.raises(client.GatewayError):
        client.chat("m", [{"role": "user", "content": "hi"}],
                    timeout_s=30, post=post, **KW)


def test_load_api_key_env_priority(monkeypatch):
    monkeypatch.setenv("PA_API_KEY", "sk-pa")
    assert client.load_api_key() == "sk-pa"
    monkeypatch.delenv("PA_API_KEY")
    monkeypatch.setenv("LF_API_KEY", "sk-lf")
    assert client.load_api_key() == "sk-lf"
