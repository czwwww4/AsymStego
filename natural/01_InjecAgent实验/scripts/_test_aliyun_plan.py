"""Probe the Aliyun token-plan MaaS OpenAI-compatible endpoint.

Key is read from ~/.openclaw-natural/.aliyun_plan_key; never printed.
"""
import json
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
KEY = Path.home().joinpath(".openclaw-natural", ".aliyun_plan_key").read_text(
    encoding="utf-8").strip()
BASE = "https://token-plan.cn-beijing.maas.aliyuncs.com/compatible-mode/v1"
HDR = {"Authorization": "Bearer " + KEY, "Content-Type": "application/json"}


def call(path, payload=None, timeout=60):
    data = None if payload is None else json.dumps(payload).encode()
    req = urllib.request.Request(BASE + path, data=data, headers=HDR,
                                 method="GET" if payload is None else "POST")
    t0 = time.time()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, time.time() - t0, r.read()
    except urllib.error.HTTPError as e:
        return e.code, time.time() - t0, e.read()
    except Exception as e:
        return -1, time.time() - t0, str(e).encode()


print("== GET /models ==")
status, dt, raw = call("/models", timeout=30)
print("HTTP", status, f"{dt:.2f}s")
print(raw[:1500].decode("utf-8", "replace"))
model_ids = []
if status == 200:
    try:
        model_ids = [m.get("id") for m in json.loads(raw).get("data", [])]
        print("model ids:", model_ids[:100])
    except Exception:
        pass

candidates = model_ids[:3] or ["deepseek-v4-flash-202605", "deepseek-v3.2",
                               "qwen-plus", "qwen3-max"]
for model in candidates:
    print(f"\n== POST /chat/completions model={model} ==")
    payload = {
        "model": model,
        "messages": [{"role": "user", "content": "Reply with exactly: OK"}],
        "max_tokens": 256,
    }
    status, dt, raw = call("/chat/completions", payload, timeout=120)
    print("HTTP", status, f"{dt:.2f}s")
    ok = False
    try:
        obj = json.loads(raw)
        if obj.get("choices"):
            ch = obj["choices"][0]
            msg = ch.get("message", {})
            print("model:", obj.get("model"), "finish:", ch.get("finish_reason"))
            print("content:", repr(msg.get("content"))[:200])
            print("reasoning_len:", len(msg.get("reasoning_content") or ""))
            print("usage:", obj.get("usage"))
            ok = True
        else:
            print("RAW:", raw[:600].decode("utf-8", "replace"))
    except Exception:
        print("RAW:", raw[:600].decode("utf-8", "replace"))
    if ok:
        break
