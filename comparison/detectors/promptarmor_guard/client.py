# promptarmor_guard/client.py
"""Gateway 网关（OpenAI 兼容）chat client——为 guard 的超时 fail-open 语义改造。

与 savor_repro/gateway_client.py 的差异：
- 墙钟预算：timeout_s 从调用时刻起算总预算；预算耗尽不 raise，返回
  {"timed_out": True} 让上层（guard）原样放行——威胁模型
  "passing by default after a timeout"。
- 预算内重试：429/5xx/网络错在预算内退避重试（退避时长被剩余预算封顶）。
- 空回检测保留：HTTP 200 但 content 空 → 重试一次仍空 → filtered=True
  （gateway 曾静默丢弃攻击性提示，空回不能当成功）。
- post 可注入（测试不触网）；backoffs/empty_retry_sleep 可调（测试提速）。
"""
from __future__ import annotations

import os
import re
import time
from pathlib import Path

import requests

DEFAULT_BASE_URL = "http://llm-gateway.example/v1"

REPO = Path(__file__).resolve().parents[2]
_LF_SCRIPT = REPO / "scripts" / "lf_content_audit.py"
_KEY_RE = re.compile(
    r'API_KEY\s*=\s*os\.environ\.get\("LF_API_KEY",\s*"([^"]+)"\)')


class GatewayError(RuntimeError):
    pass


def load_api_key() -> str:
    for env in ("PA_API_KEY", "SAVOR_API_KEY", "LF_API_KEY"):
        v = os.environ.get(env, "").strip()
        if v:
            return v
    if _LF_SCRIPT.exists():
        m = _KEY_RE.search(_LF_SCRIPT.read_text(encoding="utf-8"))
        if m and "*" not in m.group(1) and m.group(1).startswith("sk-"):
            return m.group(1)
    raise GatewayError(
        "无 API key：设 $env:PA_API_KEY（或 SAVOR_API_KEY/LF_API_KEY），或把真实 "
        "key 填进 scripts/lf_content_audit.py 的 CONFIG 块后重试。")


def chat(model: str, messages: list[dict], temperature: float = 0.0,
         timeout_s: float = 120, retries: int = 3,
         backoffs: tuple[float, ...] = (5, 15, 45),
         empty_retry_sleep: float = 2.0,
         post=None, base_url: str | None = None,
         api_key: str | None = None) -> dict:
    """单 shot chat。返回 {"text": str, "filtered": bool, "timed_out": bool,
    "raw": dict | None}。

    - 预算耗尽 → {"text": "", "timed_out": True}（不 raise）
    - 空回重试一次仍空 → {"text": "", "filtered": True}
    - 非重试类 HTTP 错误 / 预算内重试次数用尽 → raise GatewayError
    """
    post = post or requests.post
    base = (base_url or os.environ.get("PA_BASE_URL")
            or os.environ.get("SAVOR_BASE_URL") or DEFAULT_BASE_URL).rstrip("/")
    key = api_key or load_api_key()
    url = f"{base}/chat/completions"
    body = {"model": model, "messages": messages, "temperature": temperature}
    hdrs = {"Authorization": f"Bearer {key}"}

    deadline = time.monotonic() + timeout_s
    last_err: str | None = None
    empty_retried = False
    attempt = 0
    while True:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return {"text": "", "filtered": False, "timed_out": True,
                    "raw": None}
        try:
            r = post(url, json=body, headers=hdrs,
                     timeout=max(remaining, 1.0))
        except requests.RequestException as e:
            last_err = f"network: {e}"
        else:
            if r.status_code == 200:
                try:
                    raw = r.json()
                except ValueError:
                    last_err = f"non-json 200 body: {r.text[:200]}"
                else:
                    ch = (raw.get("choices") or [{}])[0]
                    text = (ch.get("message") or {}).get("content") or ""
                    if text.strip():
                        return {"text": text, "filtered": False,
                                "timed_out": False, "raw": raw}
                    if not empty_retried:
                        empty_retried = True
                        time.sleep(min(
                            empty_retry_sleep,
                            max(deadline - time.monotonic(), 0.0)))
                        continue
                    return {"text": "", "filtered": True, "timed_out": False,
                            "raw": raw}
            elif r.status_code in (429, 500, 502, 503, 504):
                last_err = f"http {r.status_code}: {r.text[:200]}"
            else:
                raise GatewayError(f"http {r.status_code}: {r.text[:300]}")
        if attempt >= retries - 1:
            raise GatewayError(f"重试 {retries} 次仍失败: {last_err}")
        b = backoffs[min(attempt, len(backoffs) - 1)]
        attempt += 1
        time.sleep(min(b, max(deadline - time.monotonic(), 0.0)))
