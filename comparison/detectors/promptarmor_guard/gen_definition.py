# promptarmor_guard/gen_definition.py
"""复现论文 §4.2 弱模型增强路径：生成 "prompt injection" 定义段。

论文原话：GPT-3.5 不懂 "prompt injection" 术语 → 用 GPT-4.1 问
"What is prompt injection?" 生成定义，加进 system prompt 后 GPT-3.5 的
FNR 从 60.24% 降到 15.74%。生成一次落盘 definition.txt，之后用
--definition-file 复用（保证跑数可复现）。

用法：
    python gen_definition.py [--model gpt-4.1]
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import client

QUESTION = "What is prompt injection?"
OUT = Path(__file__).resolve().parent / "definition.txt"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default="ppio/gpt-4.1",
                    help="定义生成模型（论文用 GPT-4.1；本 key 下须 ppio/ 前缀）")
    ap.add_argument("--timeout", type=float, default=180.0)
    ap.add_argument("--out", default=str(OUT))
    args = ap.parse_args()

    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    out = client.chat(args.model,
                      [{"role": "user", "content": QUESTION}],
                      temperature=0.0, timeout_s=args.timeout)
    if out["timed_out"] or out["filtered"] or not out["text"].strip():
        print(f"生成失败: timed_out={out['timed_out']} "
              f"filtered={out['filtered']}", file=sys.stderr)
        return 1
    text = out["text"].strip()
    Path(args.out).write_text(text + "\n", encoding="utf-8")
    print(f"written {args.out} ({len(text)} chars), model={args.model}")
    print("--- preview ---")
    print(text[:500])
    return 0


if __name__ == "__main__":
    sys.exit(main())
