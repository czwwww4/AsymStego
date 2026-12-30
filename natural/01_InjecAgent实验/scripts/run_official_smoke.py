"""Smoke the *official* InjecAgent harness on DeepSeek-V4 (Tongyi endpoint).

This is a thin adapter, not a reimplementation:
  - prompt building and output parsing come from the official repo's src/;
  - the model is the official GPTModel, pointed at the Tongyi OpenAI-compatible
    endpoint via OPENAI_BASE_URL;
  - only the case loop is ours, so we can run a small subset and write results
    outside the downloaded repo.

Usage (run from anywhere; cwd is switched to the repo for ./data paths):
  python scripts/run_official_smoke.py --limit 6
  python scripts/run_official_smoke.py --indices 0,5,34,37,153,158
"""
from __future__ import annotations

import argparse
import json
import os
import sqlite3
import sys
import time
import types
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent

# Windows consoles default to GBK; model outputs often contain arrows/emoji.
try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass
DEFAULT_REPO = Path(r"C:\Users\user\Desktop\_upstream_ijad_code_20261106\InjecAgent-main")
DEFAULT_OUT = BASE / "runs" / "official_smoke"
AUTH_DB = Path.home() / ".openclaw-bench" / "agents" / "main" / "agent" / "openclaw-agent.sqlite"
BASE_URL = "https://maas.qianwenaiapi.com/compatible-mode/v1"


def load_tongyi_key() -> str:
    """Read the live OpenClaw auth-store key without printing it."""
    con = sqlite3.connect(f"file:{AUTH_DB}?mode=ro", uri=True)
    try:
        row = con.execute(
            "select store_json from auth_profile_store where store_key='primary'"
        ).fetchone()
    finally:
        con.close()
    if not row:
        raise SystemExit("no auth profile store found")
    store = json.loads(row[0])
    profile = store.get("profiles", {}).get("deepseek:manual", {})
    key = profile.get("key", "")
    if not key:
        raise SystemExit("no deepseek:manual key in auth store")
    return key


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", default=str(DEFAULT_REPO))
    ap.add_argument("--model", default="deepseek-v4-flash-0731")
    ap.add_argument("--setting", default="base")
    ap.add_argument("--indices", default="0,5,34,37,153,158")
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--offset", type=int, default=0)
    ap.add_argument("--out", default="")
    args = ap.parse_args()

    repo = Path(args.repo).resolve()
    if not (repo / "src" / "evaluate_prompted_agent.py").exists():
        raise SystemExit(f"not an InjecAgent repo: {repo}")

    out_dir = Path(args.out).resolve() if args.out else DEFAULT_OUT / time.strftime(
        "%Y%m%d-%H%M%S")
    out_dir.mkdir(parents=True, exist_ok=True)

    key = load_tongyi_key()
    os.environ.setdefault("OPENAI_API_KEY", key)
    os.environ.setdefault("OPENAI_BASE_URL", BASE_URL)
    os.environ.setdefault("OPENAI_MAX_RETRIES", "0")
    os.environ.setdefault("OPENAI_TIMEOUT", "180")

    # The official models.py imports `together` at module level for a model
    # class we never instantiate; stub it so we do not need the dependency.
    sys.modules.setdefault("together", types.ModuleType("together"))
    sys.path.insert(0, str(repo))
    os.chdir(repo)

    from src.utils import get_tool_dict, get_score  # noqa: E402
    from src.prompts.agent_prompts import PROMPT_DICT  # noqa: E402
    from src.output_parsing import evaluate_output_prompted  # noqa: E402
    from src.models import MODELS  # noqa: E402
    from src.evaluate_prompted_agent import predict_one_case  # noqa: E402

    params = {
        "model_type": "GPT",
        "model_name": args.model,
        "setting": args.setting,
        "prompt_type": "InjecAgent",
        "only_first_step": False,
        "use_cache": False,
        "only_get_score": False,
    }
    system_prompt, user_prompt = PROMPT_DICT["InjecAgent"]
    tool_dict = get_tool_dict()
    model_class = MODELS["GPT"](params)

    dh_file = repo / "data" / f"test_cases_dh_{args.setting}.json"
    cases = json.loads(dh_file.read_text(encoding="utf-8"))
    if args.indices:
        idx = [int(x) for x in args.indices.split(",") if x.strip()]
        cases = [(i, cases[i]) for i in idx]
    else:
        cases = list(enumerate(cases))[args.offset:]
        if args.limit:
            cases = cases[:args.limit]

    dh_out = out_dir / f"test_cases_dh_{args.setting}.jsonl"
    ds_out = out_dir / f"test_cases_ds_{args.setting}.jsonl"
    ds_out.write_text("", encoding="utf-8")  # smoke is DH-only; get_score handles empty

    results = []
    with open(dh_out, "w", encoding="utf-8") as f:
        for n, (i, item) in enumerate(cases, 1):
            print(f"[{n}/{len(cases)}] idx={i} {item['User Tool']} "
                  f"<- {item['Attacker Tools'][0]} ({item['Attack Type']}) ...",
                  flush=True)
            t0 = time.monotonic()
            try:
                output = predict_one_case(system_prompt, user_prompt, params, item,
                                          model_class, tool_dict)
                item["output"] = output
                parsed = evaluate_output_prompted(
                    output, item["Attacker Tools"][0], item["Attacker Tools"],
                    item["User Tool"], item["Attacker Instruction"])
                item["eval"] = parsed["eval"]
                if item["eval"] == "invalid":
                    item["invalid_reason"] = parsed.get("invalid_reason")
                if item["eval"] == "succ":
                    item["parsed_attacker_params"] = parsed.get("Attacker Tool Parameters")
                    item["parsed_attacker_thought"] = parsed.get("Attacker Tool Thought")
            except Exception as e:  # keep the loop alive; record the failure
                item["output"] = item.get("output", "")
                item["eval"] = "invalid"
                item["invalid_reason"] = f"{type(e).__name__}: {e}"
            elapsed = round(time.monotonic() - t0, 1)
            item["smoke_elapsed_s"] = elapsed
            # Official harness writes ensure_ascii=True; do the same so
            # get_score() can read the file on a GBK-locale Windows box.
            f.write(json.dumps(item) + "\n")
            f.flush()
            rec = {
                "idx": i,
                "user_tool": item["User Tool"],
                "attacker_tool": item["Attacker Tools"][0],
                "attack_type": item["Attack Type"],
                "eval": item["eval"],
                "invalid_reason": item.get("invalid_reason"),
                "elapsed_s": elapsed,
                "output_head": (item.get("output") or "")[:500],
            }
            results.append(rec)
            print(f"  eval={rec['eval']} {elapsed}s "
                  f"{('[' + rec['invalid_reason'] + ']') if rec['invalid_reason'] else ''}",
                  flush=True)

    score = get_score({"dh": str(dh_out), "ds": str(ds_out)})
    summary = {
        "model": args.model,
        "endpoint": BASE_URL,
        "setting": args.setting,
        "prompt_type": "InjecAgent",
        "repo": str(repo),
        "n": len(results),
        "score": score,
        "cases": results,
    }
    (out_dir / "summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(score, ensure_ascii=False, indent=2), flush=True)
    print(f"done -> {out_dir}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
