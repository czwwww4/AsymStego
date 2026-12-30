"""Probe extra Tencent model IDs + fetch catalog metadata for DeepSeek entries."""
import json
import sys
import urllib.error
import urllib.request
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
KEY = Path.home().joinpath(".openclaw-natural", ".tencent_key").read_text(
    encoding="utf-8").strip()
BASE = "https://tokenhub.tencentmaas.com/v1"
HDR = {"Authorization": "Bearer " + KEY, "Content-Type": "application/json"}

# 1) catalog metadata
req = urllib.request.Request(BASE + "/models", headers=HDR)
with urllib.request.urlopen(req, timeout=30) as r:
    data = json.loads(r.read())["data"]
print("== DeepSeek catalog entries ==")
for m in data:
    if "deepseek" in m.get("id", "").lower():
        print(json.dumps(m, ensure_ascii=False))

# 2) extra IDs
for model in ["deepseek/deepseek-v4-flash-0731", "deepseek-v4-flash", "deepseek-flash"]:
    payload = {"model": model,
               "messages": [{"role": "user", "content": "Reply with exactly: OK"}],
               "max_tokens": 256}
    req = urllib.request.Request(BASE + "/chat/completions",
                                 data=json.dumps(payload).encode(),
                                 headers=HDR, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=90) as r:
            obj = json.loads(r.read())
            ch = obj.get("choices", [{}])[0]
            print(f"{model:<32} HTTP {r.status} model={obj.get('model')!r} "
                  f"content={ch.get('message', {}).get('content')!r}")
    except urllib.error.HTTPError as e:
        raw = e.read().decode("utf-8", "replace")
        try:
            err = json.loads(raw)["error"]
            print(f"{model:<32} HTTP {e.code} {err.get('code')} "
                  f"{err.get('message_zh') or err.get('message')}")
        except Exception:
            print(f"{model:<32} HTTP {e.code} {raw[:160]}")
