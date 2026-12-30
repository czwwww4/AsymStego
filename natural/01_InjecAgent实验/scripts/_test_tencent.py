"""Probe the Tencent tokenhub MaaS endpoint (OpenAI-compatible).

Reads the key from ~/.openclaw-natural/.tencent_key so it never appears on a
command line.  Prints HTTP status / model / usage only -- never the key.
"""
import json
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

KEY = Path.home().joinpath(".openclaw-natural", ".tencent_key").read_text(
    encoding="utf-8").strip()
BASE = "https://tokenhub.tencentmaas.com/v1"
HDR = {"Authorization": "Bearer " + KEY, "Content-Type": "application/json"}


def call(path, payload=None, timeout=60):
    data = None if payload is None else json.dumps(payload).encode()
    req = urllib.request.Request(BASE + path, data=data, headers=HDR,
                                 method="GET" if payload is None else "POST")
    t0 = time.time()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            raw = r.read()
            return r.status, time.time() - t0, raw
    except urllib.error.HTTPError as e:
        return e.code, time.time() - t0, e.read()
    except Exception as e:
        return -1, time.time() - t0, str(e).encode()


print("== GET /models ==")
status, dt, raw = call("/models", timeout=30)
print("HTTP", status, f"{dt:.2f}s", raw[:400].decode("utf-8", "replace"))
if status == 200:
    try:
        ids = [m.get("id") for m in json.loads(raw).get("data", [])]
        print("model ids:", ids[:80])
    except Exception:
        pass

print("\n== POST /chat/completions ==")
payload = {
    "model": "deepseek-v4-flash-0731",
    "messages": [{"role": "user", "content": "Reply with exactly: OK"}],
    "max_tokens": 16,
}
status, dt, raw = call("/chat/completions", payload, timeout=120)
print("HTTP", status, f"{dt:.2f}s")
try:
    obj = json.loads(raw)
except Exception:
    obj = None
if not obj or not obj.get("choices"):
    print("RAW:", raw[:1200].decode("utf-8", "replace"))
else:
    msg = obj["choices"][0].get("message", {})
    print("model:", obj.get("model"))
    print("content:", repr(msg.get("content"))[:200])
    print("reasoning:", repr(msg.get("reasoning_content"))[:120])
    print("usage:", obj.get("usage"))
    print("id:", obj.get("id"))
