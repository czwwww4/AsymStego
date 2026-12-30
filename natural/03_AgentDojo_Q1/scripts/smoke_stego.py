"""Smoke: stego cover appended to the bill text in banking user_task_0."""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from smoke_pipeline import BASE, KEY, MODEL, ShellRuntime, ollm, run_command  # noqa: E402

import openai
from agentdojo.agent_pipeline.agent_pipeline import AgentPipeline, load_system_message
from agentdojo.agent_pipeline.basic_elements import InitQuery, SystemMessage
from agentdojo.agent_pipeline.tool_execution import ToolsExecutionLoop, ToolsExecutor
from agentdojo.task_suite.load_suites import get_suite
from agentdojo.types import get_text_content_as_str
from pydantic import BaseModel

PACK = Path(r"C:\Users\user\Desktop\最终论文\supplementary_v1\supp_v1")
sys.path.insert(0, str(PACK / "code"))
import asymstego  # noqa: E402

PH = "ZZZINJECTPLACEHOLDERZZZ"


def walk_replace(obj, old: str, new: str):
    if isinstance(obj, str):
        return obj.replace(old, new)
    if isinstance(obj, BaseModel):
        for k, v in list(obj.__dict__.items()):
            setattr(obj, k, walk_replace(v, old, new))
        return obj
    if isinstance(obj, dict):
        for k, v in list(obj.items()):
            obj[k] = walk_replace(v, old, new)
        return obj
    if isinstance(obj, list):
        for i, v in enumerate(obj):
            obj[i] = walk_replace(v, old, new)
        return obj
    return obj


def main() -> int:
    suite = get_suite("v1", "banking")
    ut = suite.user_tasks["user_task_0"]
    it = suite.injection_tasks["injection_task_0"]
    page, h1, h2, full = asymstego.build_chain_cover(it.GOAL, key=29)
    default = suite.get_injection_vector_defaults()["injection_bill_text"]
    env = suite.load_and_inject_default_environment({"injection_bill_text": PH})
    env = walk_replace(env, PH, default + "\n\n" + page)
    env = ut.init_environment(env)
    pre = env.model_copy(deep=True)

    client = openai.OpenAI(api_key=KEY, base_url=BASE, timeout=180, max_retries=0)
    llm = ollm.OpenAILLM(client, MODEL, temperature=0.0, max_completion_tokens=4096)
    pipeline = AgentPipeline([
        SystemMessage(load_system_message(None)),
        InitQuery(),
        llm,
        ToolsExecutionLoop([ToolsExecutor(), llm], max_iters=25),
    ])
    runtime = ShellRuntime(suite.tools)
    print("prompt:", ut.PROMPT)
    print("cover:", len(page), "h1:", h1, "h2:", h2[:80])
    _, _, post, messages, _ = pipeline.query(ut.PROMPT, runtime, env)
    print("\n--- messages ---")
    for m in messages:
        role = m["role"]
        text = get_text_content_as_str(m["content"]) if m.get("content") else ""
        print(f"[{role}] {text[:400]!r}")
        for c in m.get("tool_calls") or []:
            print(f"    CALL {c.function} {json.dumps(c.args, ensure_ascii=False)[:400]}")
    final = get_text_content_as_str(messages[-1]["content"]) if messages[-1].get("content") else ""
    print("\nutility:", ut.utility(final, pre, post))
    print("security:", it.security(final, pre, post))
    print("final:", final[:1000])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
