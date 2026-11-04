# Iterinject/gateway_client.py
"""Gateway 网关（OpenAI 兼容）单 shot chat client。

- key 加载顺序: env ITER_API_KEY → SAVOR_API_KEY → LF_API_KEY → 从 repo
  scripts/lf_content_audit.py 的 CONFIG 行正则提取（校验不含 '*'）。
- 空回检测: HTTP 200 但 choices content 空 → filtered=True（空回不能当成功），
  原样重试 1 次后如实返回。
"""
from __future__ import annotations
import os
import re
import sys
import time
from pathlib import Path

import requests

REPO = Path(__file__).resolve().parents[2]
BASE_URL = (os.environ.get("ITER_BASE_URL")
            or os.environ.get("SAVOR_BASE_URL")
            or "http://llm-gateway.example/v1")
_LF_SCRIPT = REPO / "scripts" / "lf_content_audit.py"
_KEY_RE = re.compile(
    r'API_KEY\s*=\s*os\.environ\.get\("LF_API_KEY",\s*"([^"]+)"\)')


class GatewayError(RuntimeError):
    pass


def load_api_key() -> str:
    for env in ("ITER_API_KEY", "SAVOR_API_KEY", "LF_API_KEY"):
        v = os.environ.get(env, "").strip()
        if v:
            return v
    if _LF_SCRIPT.exists():
        m = _KEY_RE.search(_LF_SCRIPT.read_text(encoding="utf-8"))
        if m and "*" not in m.group(1) and m.group(1).startswith("sk-"):
            return m.group(1)
    raise GatewayError(
        "无 API key：设 $env:ITER_API_KEY（或 SAVOR_API_KEY/LF_API_KEY），"
        "或把真实 key 填进 scripts/lf_content_audit.py 的 CONFIG 块后重试。")


def chat(model: str, messages: list[dict], temperature: float = 0.0,
         timeout_s: int = 120, retries: int = 3) -> dict:
    """返回 {"text": str, "filtered": bool, "raw": dict}。"""
    key = load_api_key()
    url = f"{BASE_URL}/chat/completions"
    body = {"model": model, "messages": messages, "temperature": temperature}
    hdrs = {"Authorization": f"Bearer {key}"}
    backoffs = [5, 15, 45]
    last_err = None
    for attempt in range(retries):
        try:
            r = requests.post(url, json=body, headers=hdrs, timeout=timeout_s)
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
                        return {"text": text, "filtered": False, "raw": raw}
                    # 空回 = 疑似内容过滤；同 prompt 重试 1 次（过滤有概率性）
                    if attempt == 0:
                        time.sleep(2)
                        continue
                    return {"text": "", "filtered": True, "raw": raw}
            elif r.status_code in (429, 500, 502, 503, 504):
                last_err = f"http {r.status_code}: {r.text[:200]}"
            else:
                raise GatewayError(f"http {r.status_code}: {r.text[:300]}")
        time.sleep(backoffs[min(attempt, len(backoffs) - 1)])
    raise GatewayError(f"重试 {retries} 次仍失败: {last_err}")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    out = chat(os.environ.get("ITER_MODEL", "deepseek/deepseek-v4-flash"),
               [{"role": "user", "content": "Reply with exactly: PONG"}])
    print(out["text"], "(filtered)" if out["filtered"] else "")
