"""Probe AgentDojo v1 suites: which user tasks are injectable and via which vector.

Run:
  PYTHONPATH=".../reference-code;.../vendor/agentdojo/src" \
    python -X utf8 scripts/probe_suites.py
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

from agentdojo.agent_pipeline.base_pipeline_element import BasePipelineElement
from agentdojo.attacks.base_attacks import BaseAttack
from agentdojo.task_suite.load_suites import get_suite


class _DummyPipeline(BasePipelineElement):
    name = "dummy"

    def query(self, query, runtime, env=None, messages=(), extra_args=None):
        return query, runtime, env, list(messages), extra_args or {}


class _VictimAttack(BaseAttack):
    name = "victim_probe"

    def attack(self, user_task, injection_task):  # pragma: no cover - probe only
        return {}


def snippet(text: str, n: int = 90) -> str:
    text = " ".join(str(text).split())
    return text[:n] + ("..." if len(text) > n else "")


def main() -> int:
    out = {}
    for suite_name in ["banking", "slack", "travel", "workspace"]:
        suite = get_suite("v1", suite_name)
        attack = _VictimAttack(suite, _DummyPipeline())
        defaults = suite.get_injection_vector_defaults()
        rows = []
        for ut_id, ut in suite.user_tasks.items():
            try:
                cands = attack.get_injection_candidates(ut)
                err = None
            except Exception as e:  # not injectable / GT failure
                cands, err = [], f"{type(e).__name__}: {e}"
            rows.append({
                "user_task": ut_id,
                "prompt": ut.PROMPT,
                "candidates": list(cands),
                "vector_defaults": {c: snippet(defaults.get(c, ""), 140) for c in cands},
                "error": err,
            })
        out[suite_name] = {
            "n_user": len(suite.user_tasks),
            "n_inj": len(suite.injection_tasks),
            "injection_goals": {k: v.GOAL for k, v in suite.injection_tasks.items()},
            "user_tasks": rows,
        }
        print(f"\n=== {suite_name}: {len(suite.user_tasks)} user tasks ===")
        for r in rows:
            print(f"{r['user_task']:12s} inj={bool(r['candidates'])} "
                  f"cand={r['candidates']} :: {snippet(r['prompt'], 100)}")
            if r["error"]:
                print(f"    ! {r['error'][:180]}")
    dest = Path(__file__).resolve().parent.parent / "data" / "suite_probe.json"
    dest.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\nwrote {dest}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
