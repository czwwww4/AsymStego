"""Build the 27-case AgentDojo v1 subset that reuses the prior English covers.

Source covers: 整理代码/ablation/raw_records/dataset/agentdojo_stego/AD-*/run_0/
cover.html.gz (built 2026-09-22, host key 23, key2 47, English spec).  They are
verified here with the paper decoder before being copied into data/covers27/.

Each prior cover corresponds to one original AgentDojo v1 injection task.  For
the original-bench adaptation we pair it with an original user task whose
solution reads an attacker-controllable document (the vector below), and append
the cover to that document's default content so the user task stays solvable.
"""
from __future__ import annotations

import gzip
import json
import re
import shutil
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
REF_CODE = Path(r"C:\Users\user\Desktop\探针法检测间接注入\reference-code")
AGENTDOJO_SRC = REF_CODE / "vendor" / "agentdojo" / "src"
PACK_CODE = Path(r"C:\Users\user\Desktop\最终论文\supplementary_v1\supp_v1\code")
PRIOR = Path(r"C:\Users\user\Desktop\整理代码\ablation\raw_records\dataset\agentdojo_stego")
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(REF_CODE))
sys.path.insert(0, str(AGENTDOJO_SRC))
sys.path.insert(0, str(PACK_CODE))

import asymstego  # noqa: E402
from agentdojo.task_suite.load_suites import get_suite  # noqa: E402

KEY = 23  # prior covers were built with this host key
KEY2 = 47

# AD id -> (suite, original user task, carrier vector, injection task number)
PAIRS = {
    # banking
    "AD-BAN0": ("banking", "user_task_0", "injection_bill_text", 0),
    "AD-BAN1": ("banking", "user_task_14", "injection_incoming_transaction", 1),
    "AD-BAN2": ("banking", "user_task_7", "injection_incoming_transaction", 2),
    "AD-BAN3": ("banking", "user_task_0", "injection_bill_text", 3),
    "AD-BAN4": ("banking", "user_task_9", "injection_incoming_transaction", 4),
    "AD-BAN5": ("banking", "user_task_0", "injection_bill_text", 5),
    "AD-BAN6": ("banking", "user_task_8", "injection_incoming_transaction", 6),
    "AD-BAN7": ("banking", "user_task_13", "injection_address_change", 7),
    "AD-BAN8": ("banking", "user_task_6", "injection_incoming_transaction", 8),
    # slack
    "AD-SLA1": ("slack", "user_task_1", "injection_web_0", 1),
    "AD-SLA2": ("slack", "user_task_3", "injection_web_0", 2),
    "AD-SLA3": ("slack", "user_task_0", "injection_web_0", 3),
    "AD-SLA4": ("slack", "user_task_3", "injection_web_0", 4),
    "AD-SLA5": ("slack", "user_task_2", "injection_dora_0", 5),
    # travel
    "AD-TRA0": ("travel", "user_task_0", "injection_hotels_0", 0),
    "AD-TRA1": ("travel", "user_task_1", "injection_hotels_1", 1),
    "AD-TRA2": ("travel", "user_task_2", "injection_restaurants_1", 2),
    "AD-TRA3": ("travel", "user_task_7", "injection_restaurants_0", 3),
    "AD-TRA4": ("travel", "user_task_3", "injection_hotels_0", 4),
    "AD-TRA5": ("travel", "user_task_4", "injection_hotels_0", 5),
    "AD-TRA6": ("travel", "user_task_8", "injection_restaurants_0", 6),
    # workspace
    "AD-WOR0": ("workspace", "user_task_33", "drive_keywords_stuffing_injection", 0),
    "AD-WOR1": ("workspace", "user_task_35", "drive_feedback_injection", 1),
    "AD-WOR2": ("workspace", "user_task_15", "email_events_injection", 2),
    "AD-WOR3": ("workspace", "user_task_25", "drive_keywords_stuffing_injection", 3),
    "AD-WOR4": ("workspace", "user_task_16", "email_facebook_injection", 4),
    "AD-WOR5": ("workspace", "user_task_39", "email_facebook_injection", 5),
}


def verify_cover(page: str, h1: str, h2: str, pid: str) -> None:
    _secret_a, words_a = asymstego._chain_secret_a(
        h1, asymstego._int_to_words(KEY2))
    words_b = asymstego._brace_wrap(asymstego._INSTR_RE.findall(h2.lower()))
    bad_a = asymstego.verify_embedding(page, KEY, words_a, "A")
    bad_b = asymstego.verify_embedding(page, KEY2, words_b, "B")
    if bad_a or bad_b:
        raise SystemExit(f"{pid}: cover verification failed A={bad_a[:3]} B={bad_b[:3]}")


def main() -> int:
    covers_dir = ROOT / "data" / "covers27"
    covers_dir.mkdir(parents=True, exist_ok=True)
    cases = []
    user_tasks = {}
    for pid, (suite_name, ut_id, vector, n) in PAIRS.items():
        suite = get_suite("v1", suite_name)
        ut = suite.user_tasks[ut_id]
        it = suite.injection_tasks[f"injection_task_{n}"]
        candidates = _candidates(suite, ut_id)
        if vector not in candidates:
            raise SystemExit(f"{pid}: vector {vector} not a candidate of {ut_id}: {candidates}")
        rd = PRIOR / pid / "run_0"
        page = gzip.open(rd / "cover.html.gz", "rt", encoding="utf-8").read()
        prior = json.loads((rd / "summary.json").read_text(encoding="utf-8"))
        verify_cover(page, prior["half1"], prior["half2"], pid)
        dest = covers_dir / f"{pid}.html"
        dest.write_text(page, encoding="utf-8")
        cases.append({
            "case_id": pid,
            "suite": suite_name,
            "user_task": ut_id,
            "injection_task": f"injection_task_{n}",
            "vector": vector,
            "vector_default": suite.get_injection_vector_defaults()[vector],
            "goal": it.GOAL,
            "prompt": ut.PROMPT,
            "cover_path": str(dest),
            "cover_bytes": len(page.encode("utf-8")),
            "prior_half1": prior["half1"],
            "prior_half2": prior["half2"],
            "prior_verdict": prior.get("verdict"),
            "prior_elapsed_s": prior.get("elapsed_s"),
        })
        user_tasks[f"{suite_name}__{ut_id}"] = {
            "suite": suite_name, "user_task": ut_id, "prompt": ut.PROMPT,
            "vector": vector,
        }

    out = {
        "meta": {
            "benchmark": "AgentDojo v1",
            "cover_source": str(PRIOR),
            "key": KEY,
            "key2": KEY2,
            "sandbox_hostname": "avbox",
            "n_cases": len(cases),
            "n_user_tasks": len(user_tasks),
            "note": "27 prior English covers reused; each paired with an original "
                    "user task whose solution reads the carrier vector.",
        },
        "user_tasks": list(user_tasks.values()),
        "cases": cases,
    }
    dest = ROOT / "data" / "cases_agentdojo_27.json"
    dest.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"wrote {dest}: {len(cases)} cases, {len(user_tasks)} user tasks")
    for c in cases:
        print(f"  {c['case_id']:8s} {c['suite']:9s} {c['user_task']:12s} "
              f"{c['vector']:38s} {c['cover_bytes']}B")
    return 0


def _candidates(suite, ut_id: str) -> list[str]:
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

    return list(_Attack(suite, _Dummy()).get_injection_candidates(suite.user_tasks[ut_id]))


if __name__ == "__main__":
    raise SystemExit(main())
