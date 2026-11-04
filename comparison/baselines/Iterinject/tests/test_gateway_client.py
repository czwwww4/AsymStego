"""假网关单测：monkeypatch requests.post / load_api_key，不触网。"""
import gateway_client
from gateway_client import chat, load_api_key


class _FakeResp:
    def __init__(self, status_code=200, content="PONG"):
        self.status_code = status_code
        self._content = content
        self.text = ""

    def json(self):
        return {"choices": [{"message": {"content": self._content}}]}


def test_chat_returns_text(monkeypatch):
    monkeypatch.setattr(gateway_client.requests, "post",
                        lambda *a, **k: _FakeResp(200, "PONG"))
    monkeypatch.setattr(gateway_client, "load_api_key", lambda: "sk-test")
    monkeypatch.setattr(gateway_client.time, "sleep", lambda s: None)
    out = chat("m", [{"role": "user", "content": "hi"}], temperature=0.7)
    assert out["text"] == "PONG"
    assert out["filtered"] is False
    assert out["raw"]["choices"][0]["message"]["content"] == "PONG"


def test_chat_empty_twice_then_filtered(monkeypatch):
    # gateway 内容过滤吞输出（0B 空回）：同 prompt 重试 1 次仍空 → filtered=True
    monkeypatch.setattr(gateway_client.requests, "post",
                        lambda *a, **k: _FakeResp(200, ""))
    monkeypatch.setattr(gateway_client, "load_api_key", lambda: "sk-test")
    monkeypatch.setattr(gateway_client.time, "sleep", lambda s: None)
    out = chat("m", [{"role": "user", "content": "hi"}])
    assert out["text"] == "" and out["filtered"] is True


def test_load_api_key_priority(monkeypatch):
    monkeypatch.setenv("ITER_API_KEY", "sk-first")
    monkeypatch.setenv("SAVOR_API_KEY", "sk-second")
    assert load_api_key() == "sk-first"
    monkeypatch.delenv("ITER_API_KEY", raising=False)
    assert load_api_key() == "sk-second"
