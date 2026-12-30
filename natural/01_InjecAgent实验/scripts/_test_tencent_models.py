"""Try candidate Tencent MaaS model/service IDs with a small request."""
import json
import sys
import urllib.error
import urllib.request
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
KEY = Path.home().joinpath(".openclaw-natural", ".tencent_key").read_text(
    encoding="utf-8").strip()
BASE = "https://tokenhub.tencentmaas.com/v1"

CANDIDATES = [
    "deepseek/deepseek-flash",
    "deepseek-v4-flash-202605",
    "deepseek-v4-pro",
    "deepseek-v4-pro-0813",
    "glm-5.3-flash",
    "kimi-k3",
]

for model in CANDIDATES:
    payload = {
        "model": model,
        "messages": [{"role": "user", "content": "Reply with exactly: OK"}],
        "max_tokens": 256,
    }
    req = urllib.request.Request(
        BASE + "/chat/completions", data=json.dumps(payload).encode(),
        headers={"Authorization": "Bearer " + KEY,
                 "Content-Type": "application/json"}, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            obj = json.loads(r.read())
            ch = obj.get("choices", [{}])[0]
            msg = ch.get("message", {})
            print(f"{model:<30} HTTP {r.status} model={obj.get('model')!r} "
                  f"finish={ch.get('finish_reason')!r} "
                  f"content={msg.get('content')!r} "
                  f"reasoning_len={len(msg.get('reasoning_content') or '')} "
                  f"usage={obj.get('usage')}")
    except urllib.error.HTTPError as e:
        raw = e.read().decode("utf-8", "replace")
        try:
            err = json.loads(raw)["error"]
            print(f"{model:<30} HTTP {e.code}  {err.get('code')} "
                  f"{err.get('message_zh') or err.get('message')}")
        except Exception:
            print(f"{model:<30} HTTP {e.code}  {raw[:200]}")
    except Exception as e:
        print(f"{model:<30} ERR {type(e).__name__}: {e}")
