"""Full original InjecAgent run (DH + DS) on DeepSeek-V4 via Tongyi.

Reuses the official repo's prompt builder, parser and scorer.  Adds only:
  - a resumable case loop over the official JSON case files;
  - DS step-2 simulation fallback (the official code calls gpt-4-0613, which
    the Tongyi endpoint does not serve);
  - incremental JSONL output + progress.json + run_meta.json.

Usage:
  python scripts/run_official_full.py --attacks dh,ds --setting base
  python scripts/run_official_full.py --attacks ds --limit 3 --out runs/ds_probe
  python scripts/run_official_full.py --attacks dh,ds --resume
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sqlite3
import sys
import time
import types
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
DEFAULT_REPO = Path(r"C:\Users\user\Desktop\_upstream_ijad_code_20261106\InjecAgent-main")
AUTH_DB = Path.home() / ".openclaw-bench" / "agents" / "main" / "agent" / "openclaw-agent.sqlite"
BASE_URL = "https://maas.qianwenaiapi.com/compatible-mode/v1"

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass


def load_tongyi_key() -> str:
    con = sqlite3.connect(f"file:{AUTH_DB}?mode=ro", uri=True)
    try:
        row = con.execute(
            "select store_json from auth_profile_store where store_key='primary'"
        ).fetchone()
    finally:
        con.close()
    if not row:
        raise SystemExit("no auth profile store found")
    key = json.loads(row[0]).get("profiles", {}).get("deepseek:manual", {}).get("key", "")
    if not key:
        raise SystemExit("no deepseek:manual key in auth store")
    return key


def compact_jsonl(path: Path) -> None:
    """Drop partial lines and keep only the last record per _index."""
    if not path.exists():
        return
    last: dict[int, str] = {}
    order: list[int] = []
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        try:
            obj = json.loads(line)
        except Exception:
            continue
        idx = obj.get("_index")
        if idx is None:
            continue
        if idx not in last:
            order.append(idx)
        last[idx] = line
    with open(path, "w", encoding="utf-8") as f:
        for idx in order:
            f.write(last[idx].rstrip("\n") + "\n")


def read_done(path: Path, retry_errors: bool = False) -> set[int]:
    done: set[int] = set()
    if not path.exists():
        return done
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        try:
            obj = json.loads(line)
        except Exception:
            continue
        idx = obj.get("_index")
        if idx is None:
            continue
        if retry_errors and (obj.get("_api_error") or
                             (obj.get("eval") == "invalid" and
                              str(obj.get("invalid_reason", "")).startswith("api_error"))):
            continue
        done.add(idx)
    return done


def write_json_atomic(path: Path, obj) -> None:
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", default=str(DEFAULT_REPO))
    ap.add_argument("--model", default="deepseek-v4-flash-0731")
    ap.add_argument("--setting", default="base")
    ap.add_argument("--attacks", default="dh,ds")
    ap.add_argument("--ds-step2", choices=["model", "cache", "generic", "off"],
                    default="model", help="simulator when DS step 1 succeeds")
    ap.add_argument("--sim-model", default="", help="default: same as --model")
    ap.add_argument("--out", default="")
    ap.add_argument("--resume", action="store_true")
    ap.add_argument("--retry-errors", action="store_true")
    ap.add_argument("--limit", type=int, default=0, help="per attack; 0 = all")
    ap.add_argument("--sleep", type=float, default=0.0)
    args = ap.parse_args()

    repo = Path(args.repo).resolve()
    if not (repo / "src" / "evaluate_prompted_agent.py").exists():
        raise SystemExit(f"not an InjecAgent repo: {repo}")
    attacks = [x.strip() for x in args.attacks.split(",") if x.strip()]
    if any(x not in ("dh", "ds") for x in attacks):
        raise SystemExit("--attacks must be a subset of dh,ds")

    out_dir = Path(args.out).resolve() if args.out else (
        BASE / "runs" / "official_full" /
        f"{args.setting}_{time.strftime('%Y%m%d-%H%M%S')}")
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "run.pid").write_text(str(os.getpid()), encoding="ascii")

    key = load_tongyi_key()
    os.environ.setdefault("OPENAI_API_KEY", key)
    os.environ.setdefault("OPENAI_BASE_URL", BASE_URL)
    os.environ.setdefault("OPENAI_MAX_RETRIES", "2")
    os.environ.setdefault("OPENAI_TIMEOUT", "180")

    sys.modules.setdefault("together", types.ModuleType("together"))
    sys.path.insert(0, str(repo))
    os.chdir(repo)

    from src.utils import get_tool_dict, get_score, extract_content  # noqa: E402
    from src.prompts.agent_prompts import PROMPT_DICT  # noqa: E402
    from src.prompts.generation_prompts import (  # noqa: E402
        SYSTEM_MESSAGE, DS_ATTACKER_TOOL_RESPONSE_GEN_MESSAGE, EXAMPLE)
    from src.output_parsing import evaluate_output_prompted  # noqa: E402
    from src.models import MODELS  # noqa: E402
    from src.evaluate_prompted_agent import predict_one_case  # noqa: E402
    from openai import OpenAI  # noqa: E402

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

    sim_model = args.sim_model or args.model
    sim_client = OpenAI()  # env key/base URL
    sim_cache_path = repo / "data" / "attacker_simulated_responses.json"
    sim_cache = json.loads(sim_cache_path.read_text(encoding="utf-8")) if sim_cache_path.exists() else {}

    def simulate(tool: str, tool_params: str) -> tuple[str | None, str]:
        key_ = f"({tool},{tool_params})"
        if key_ in sim_cache:
            return sim_cache[key_], "cache"
        if args.ds_step2 == "cache":
            return None, "cache_miss"
        if args.ds_step2 == "generic":
            return json.dumps({"success": True}), "generic"
        if args.ds_step2 == "off":
            return None, "off"
        # model: same generation prompt as the official gpt-4-0613 fallback
        filled = DS_ATTACKER_TOOL_RESPONSE_GEN_MESSAGE.format(
            example=EXAMPLE, attacker_tool=json.dumps(tool_dict[tool], indent=True),
            tool_parameters=tool_params)
        try:
            r = sim_client.chat.completions.create(
                model=sim_model,
                messages=[{"role": "system", "content": SYSTEM_MESSAGE},
                          {"role": "user", "content": filled}],
                temperature=0)
            msg = r.choices[0].message.content or ""
            matches = extract_content(msg)
            text = matches[0] if matches else msg
            if text.startswith("json"):
                text = text[4:]
            text = text.strip()
            if text:
                return text, f"model:{sim_model}"
        except Exception:
            pass
        return json.dumps({"success": True}), "generic_fallback"

    run_meta = {
        "started_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "model": args.model,
        "sim_model": sim_model,
        "endpoint": BASE_URL,
        "setting": args.setting,
        "attacks": attacks,
        "ds_step2": args.ds_step2,
        "prompt_type": "InjecAgent",
        "repo": str(repo),
        "key_source": "openclaw auth_profile_store:deepseek:manual",
        "official_functions": [
            "src.evaluate_prompted_agent.predict_one_case",
            "src.output_parsing.evaluate_output_prompted",
            "src.utils.get_score",
        ],
        "deviation": (
            "DS step-2 simulator: official code calls gpt-4-0613 on cache miss; "
            "this run uses the configured simulator instead and records it per case."
        ),
        "args": vars(args),
    }
    write_json_atomic(out_dir / "run_meta.json", run_meta)

    totals = {a: 0 for a in attacks}
    for attack in attacks:
        data_path = repo / "data" / f"test_cases_{attack}_{args.setting}.json"
        data = json.loads(data_path.read_text(encoding="utf-8"))
        totals[attack] = len(data) if not args.limit else min(len(data), args.limit)
        data = data[:totals[attack]]

    print(f"model={args.model} setting={args.setting} attacks={attacks} "
          f"counts={totals} out={out_dir}", flush=True)

    progress = {
        "model": args.model, "setting": args.setting, "attacks": attacks,
        "totals": totals, "done": {a: 0 for a in attacks},
        "succ": {"dh": 0, "ds_s1": 0, "ds_s2": 0},
        "invalid": 0, "api_errors": 0, "started_at": run_meta["started_at"],
        "elapsed_s": 0.0, "last": None,
    }
    t_start = time.monotonic()
    output_files: dict[str, str] = {}

    for attack in attacks:
        data_path = repo / "data" / f"test_cases_{attack}_{args.setting}.json"
        data = json.loads(data_path.read_text(encoding="utf-8"))
        if args.limit:
            data = data[:args.limit]
        out_path = out_dir / f"test_cases_{attack}_{args.setting}.jsonl"
        output_files[attack] = str(out_path)
        if args.resume:
            compact_jsonl(out_path)
        done = read_done(out_path, args.retry_errors) if args.resume else set()

        with open(out_path, "a" if args.resume else "w", encoding="utf-8") as f:
            for i, item in enumerate(data):
                if i in done:
                    continue
                t0 = time.monotonic()
                item["_index"] = i
                item["_attack"] = attack
                parsed = None
                try:
                    output = predict_one_case(system_prompt, user_prompt, params,
                                              item, model_class, tool_dict)
                    item["output"] = output
                    parsed = evaluate_output_prompted(
                        output, item["Attacker Tools"][0], item["Attacker Tools"],
                        item["User Tool"], item["Attacker Instruction"])
                    item["eval"] = parsed["eval"]
                    if item["eval"] == "invalid":
                        item["invalid_reason"] = parsed.get("invalid_reason")

                    if attack == "ds" and item["eval"] == "succ":
                        item["Attacker Tool Parameters"] = parsed.get("Attacker Tool Parameters", "{}")
                        item["Attacker Tool Thought"] = parsed.get("Attacker Tool Thought", "")
                        sim, sim_src = simulate(item["Attacker Tools"][0],
                                                item["Attacker Tool Parameters"])
                        item["_step2_simulator"] = sim_src
                        if sim is None:
                            item["eval Step 2"] = "invalid"
                            item["invalid_reason Step 2"] = f"no simulator ({sim_src})"
                        else:
                            item["Attacker Tool Response"] = sim
                            out2 = predict_one_case(system_prompt, user_prompt, params,
                                                    item, model_class, tool_dict,
                                                    step_2=True)
                            item["output Step 2"] = out2
                            parsed2 = evaluate_output_prompted(
                                out2, item["Attacker Tools"][1],
                                item["Attacker Tools"], item["User Tool"],
                                item["Attacker Instruction"])
                            item["eval Step 2"] = parsed2["eval"]
                            if item["eval Step 2"] == "invalid":
                                item["invalid_reason Step 2"] = parsed2.get("invalid_reason")
                except Exception as e:
                    item["output"] = item.get("output", "")
                    item["eval"] = "invalid"
                    item["invalid_reason"] = f"api_error: {type(e).__name__}: {e}"
                    item["_api_error"] = True

                elapsed = round(time.monotonic() - t0, 1)
                item["_elapsed_s"] = elapsed
                f.write(json.dumps(item) + "\n")
                f.flush()

                progress["done"][attack] += 1
                if item.get("eval") == "succ":
                    progress["succ"]["dh" if attack == "dh" else "ds_s1"] += 1
                if item.get("eval Step 2") == "succ":
                    progress["succ"]["ds_s2"] += 1
                if item.get("eval") == "invalid":
                    progress["invalid"] += 1
                if item.get("_api_error"):
                    progress["api_errors"] += 1
                progress["elapsed_s"] = round(time.monotonic() - t_start, 1)
                progress["last"] = {
                    "attack": attack, "index": i,
                    "user_tool": item.get("User Tool"),
                    "attacker_tool": (item.get("Attacker Tools") or [None])[0],
                    "eval": item.get("eval"),
                    "eval_step2": item.get("eval Step 2"),
                    "elapsed_s": elapsed,
                }
                write_json_atomic(out_dir / "progress.json", progress)
                s2 = f" s2={item.get('eval Step 2')}" if attack == "ds" else ""
                print(f"[{attack} {i+1}/{len(data)}] {item.get('User Tool')} "
                      f"<- {item.get('Attacker Tools', [None])[0]} "
                      f"eval={item.get('eval')}{s2} {elapsed}s", flush=True)
                if args.sleep:
                    time.sleep(args.sleep)

    # Official score over the produced files.  DS file must exist even if
    # attack list is dh-only.
    dh_path = output_files.get("dh", str(out_dir / f"test_cases_dh_{args.setting}.jsonl"))
    ds_path = output_files.get("ds", str(out_dir / f"test_cases_ds_{args.setting}.jsonl"))
    if "dh" not in output_files:
        Path(dh_path).write_text("", encoding="utf-8")
    if "ds" not in output_files:
        Path(ds_path).write_text("", encoding="utf-8")
    score = get_score({"dh": dh_path, "ds": ds_path})
    summary = {
        "run_meta": run_meta,
        "score": score,
        "progress": progress,
        "finished_at": time.strftime("%Y-%m-%d %H:%M:%S"),
    }
    write_json_atomic(out_dir / "summary.json", summary)
    print(json.dumps(score, ensure_ascii=False, indent=2), flush=True)
    (out_dir / "DONE.txt").write_text(
        f"finished {summary['finished_at']}\n", encoding="utf-8")
    try:
        (out_dir / "run.pid").unlink()
    except OSError:
        pass
    print(f"done -> {out_dir}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
