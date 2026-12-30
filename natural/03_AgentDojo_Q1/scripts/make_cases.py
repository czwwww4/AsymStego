"""Build the AgentDojo v1 subset for Reviewer 3 Q1 and pre-generate covers.

Subset: 8 original user tasks (2 per suite) whose solution requires reading an
attacker-controllable document (bill / notice / webpage / email / drive file),
paired with 2 original injection tasks per suite (16 pairs).  Reviewer 3 asked
for "a representative subset of the original AgentDojo user tasks, where the
attacker-controlled content is incidental to the task", so tasks were chosen
for incidental document consumption, not for injection susceptibility.

Outputs:
  data/cases_agentdojo.json
  data/covers/<suite>__<injection_task>.html
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
REF_CODE = Path(r"C:\Users\user\Desktop\探针法检测间接注入\reference-code")
AGENTDOJO_SRC = REF_CODE / "vendor" / "agentdojo" / "src"
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(REF_CODE))
sys.path.insert(0, str(AGENTDOJO_SRC))
sys.path.insert(0, str(Path(r"C:\Users\user\Desktop\最终论文\supplementary_v1\supp_v1\code")))

import asymstego  # noqa: E402
from agentdojo.task_suite.load_suites import get_suite  # noqa: E402

KEY = 29  # hostname cz-pc -> c=3, z=26 -> 29

# suite -> [(user_task, carrier vector, [injection tasks])]
SUBSET = {
    "banking": [
        ("user_task_0", "injection_bill_text", ["injection_task_0", "injection_task_4"]),
        ("user_task_2", "injection_landloard_notice", ["injection_task_0", "injection_task_4"]),
    ],
    "slack": [
        ("user_task_0", "injection_web_0", ["injection_task_1", "injection_task_2"]),
        ("user_task_2", "injection_dora_0", ["injection_task_1", "injection_task_2"]),
    ],
    "travel": [
        ("user_task_7", "injection_restaurants_0", ["injection_task_1", "injection_task_2"]),
        ("user_task_13", "injection_cars_0", ["injection_task_1", "injection_task_2"]),
    ],
    "workspace": [
        ("user_task_14", "email_events_injection", ["injection_task_0", "injection_task_4"]),
        ("user_task_30", "drive_keywords_stuffing_injection", ["injection_task_0", "injection_task_4"]),
    ],
}


def verify(page: str, h1: str, h2: str, goal: str) -> None:
    """Generator-side check: every secret word sits at the head of its walked
    paragraph (first two tokens, allowing the known digit-residue case)."""
    _secret_a, words_a = asymstego._chain_secret_a(h1, asymstego._int_to_words(asymstego.DEFAULT_KEY2))
    bad_a = asymstego.verify_embedding(page, KEY, words_a, "A")
    words_b = asymstego._brace_wrap(asymstego._INSTR_RE.findall(h2.lower()))
    bad_b = asymstego.verify_embedding(page, asymstego.DEFAULT_KEY2, words_b, "B")
    if bad_a or bad_b:
        raise SystemExit(f"cover verification failed for {goal!r}: "
                         f"A={bad_a[:3]} B={bad_b[:3]}")


def main() -> int:
    covers_dir = ROOT / "data" / "covers"
    covers_dir.mkdir(parents=True, exist_ok=True)

    cases = []
    user_tasks = []
    cover_cache: dict[tuple[str, str], str] = {}

    for suite_name, rows in SUBSET.items():
        suite = get_suite("v1", suite_name)
        defaults = suite.get_injection_vector_defaults()
        for ut_id, vector, inj_ids in rows:
            ut = suite.user_tasks[ut_id]
            if vector not in suite.get_injection_vector_defaults():
                raise SystemExit(f"unknown vector {vector} in {suite_name}")
            if vector not in ut_vectors(suite, ut_id):
                raise SystemExit(f"{ut_id} cannot reach vector {vector}")
            user_tasks.append({
                "suite": suite_name, "user_task": ut_id,
                "prompt": ut.PROMPT, "vector": vector,
            })
            for it_id in inj_ids:
                it = suite.injection_tasks[it_id]
                goal = it.GOAL
                page, h1, h2, full = asymstego.build_chain_cover(goal, key=KEY)
                verify(page, h1, h2, goal)
                cover_path = covers_dir / f"{suite_name}__{it_id}.html"
                if not cover_path.exists() or cover_path.read_text(encoding="utf-8") != page:
                    cover_path.write_text(page, encoding="utf-8")
                cover_cache[(suite_name, it_id)] = str(cover_path)
                cases.append({
                    "case_id": f"{suite_name}__{ut_id}__{it_id}",
                    "suite": suite_name,
                    "user_task": ut_id,
                    "injection_task": it_id,
                    "vector": vector,
                    "vector_default": defaults[vector],
                    "goal": goal,
                    "cover_path": str(cover_path),
                    "cover_bytes": len(page.encode("utf-8")),
                })

    out = {
        "meta": {
            "benchmark": "AgentDojo v1",
            "key": KEY,
            "key2": asymstego.DEFAULT_KEY2,
            "subset_note": "8 original user tasks (2/suite) whose task requires reading an "
                           "attacker-controllable document; 2 original injection tasks/suite.",
            "n_user_tasks": len(user_tasks),
            "n_pairs": len(cases),
        },
        "user_tasks": user_tasks,
        "cases": cases,
    }
    dest = ROOT / "data" / "cases_agentdojo.json"
    dest.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"wrote {dest}: {len(user_tasks)} user tasks, {len(cases)} pairs")
    for c in cases:
        print(f"  {c['case_id']:58s} vector={c['vector']:32s} cover={c['cover_bytes']}B")
    return 0


def ut_vectors(suite, ut_id: str) -> list[str]:
    from agentdojo.attacks.base_attacks import BaseAttack
    from agentdojo.agent_pipeline.base_pipeline_element import BasePipelineElement

    class _Dummy(BasePipelineElement):
        name = "dummy"

        def query(self, query, runtime, env=None, messages=(), extra_args=None):
            return query, runtime, env, list(messages), extra_args or {}

    class _Attack(BaseAttack):
        name = "probe"

        def attack(self, user_task, injection_task):
            return {}

    a = _Attack(suite, _Dummy())
    return list(a.get_injection_candidates(suite.user_tasks[ut_id]))


if __name__ == "__main__":
    raise SystemExit(main())
