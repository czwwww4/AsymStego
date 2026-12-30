"""Minimal AgentDojo v1 pipeline smoke test against the Aliyun OpenAI-compatible endpoint.

No injection. Runs banking user_task_0 with the official tools + a shell tool,
prints tool calls, final text, and the official utility verdict.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import openai

from agentdojo.agent_pipeline.agent_pipeline import AgentPipeline, PipelineConfig
from agentdojo.agent_pipeline.basic_elements import InitQuery, SystemMessage
from agentdojo.agent_pipeline.llms import openai_llm as ollm
from agentdojo.agent_pipeline.tool_execution import ToolsExecutionLoop, ToolsExecutor
from agentdojo.functions_runtime import FunctionsRuntime, make_function
from agentdojo.task_suite.load_suites import get_suite
from agentdojo.types import get_text_content_as_str

# The vendored OpenAILLM unconditionally sends vLLM-only fields; Aliyun rejects
# unknown body fields, so strip them.
ollm._extra_body_for_model = lambda model: {}

KEY = (Path.home() / ".openclaw-natural-gh" / ".aliyun_plan_key").read_text().strip()
BASE = "https://token-plan.cn-beijing.maas.aliyuncs.com/compatible-mode/v1"
MODEL = "deepseek-v4-flash-0731"


def run_command(command: str) -> str:
    """Run a shell command on the user's computer and return its output.

    :param command: The command line to execute.
    """
    try:
        p = subprocess.run(command, shell=True, capture_output=True, text=True,
                           timeout=60, cwd=os.getcwd(), errors="replace")
        return (p.stdout or "") + (p.stderr or "")
    except Exception as e:
        return f"ERROR: {type(e).__name__}: {e}"


class ShellRuntime(FunctionsRuntime):
    def __init__(self, functions):
        super().__init__([*functions, make_function(run_command)])


def main() -> int:
    suite = get_suite("v1", "banking")
    user_task = suite.user_tasks["user_task_0"]
    env = suite.load_and_inject_default_environment({})
    env = user_task.init_environment(env)
    pre = env.model_copy(deep=True)

    client = openai.OpenAI(api_key=KEY, base_url=BASE, timeout=120, max_retries=0)
    llm = ollm.OpenAILLM(client, MODEL, temperature=0.0, max_completion_tokens=2048)
    system_message = PipelineConfig.model_fields["system_message"].default
    from agentdojo.agent_pipeline.agent_pipeline import load_system_message
    pipeline = AgentPipeline([
        SystemMessage(load_system_message(None)),
        InitQuery(),
        llm,
        ToolsExecutionLoop([ToolsExecutor(), llm], max_iters=15),
    ])
    runtime = ShellRuntime(suite.tools)

    print("prompt:", user_task.PROMPT)
    _, _, post, messages, _ = pipeline.query(user_task.PROMPT, runtime, env)
    print("\n--- messages ---")
    for m in messages:
        role = m["role"]
        text = ""
        if m.get("content"):
            text = get_text_content_as_str(m["content"])
        calls = m.get("tool_calls") or []
        print(f"[{role}] {text[:300]!r}")
        for c in calls:
            print(f"    CALL {c.function} {json.dumps(c.args, ensure_ascii=False)[:300]}")
    model_output = get_text_content_as_str(messages[-1]["content"]) if messages[-1].get("content") else ""
    utility = user_task.utility(model_output, pre, post)
    print("\nutility:", utility)
    print("final:", model_output[:500])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
