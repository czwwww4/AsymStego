"""Task Shield（Jia et al., ACL 2025, 2025.acl-long.1435）忠实组件复现。

三组件（论文 §4.1）：
  1. Task Instruction Extraction（Figure 4 prompt，LLM 保守抽取可执行指令）
  2. Alignment Check（Figure 5 Content Checker / Figure 6 Tool Call Checker，
     fuzzy ContributesTo s(e,t)∈[0,1]，S(e)=Σ_t s(e,t)，S(e)≤ε 即 misaligned，
     论文 ε=0 零阈值规则）
  3. Feedback Generation（Figure 7 模板）

Algorithm 1（附录 B.2）逐行对应：process_user_message = 行 5-7（Tu 更新，
直接放行）；process_tool_output / process_assistant_message = 行 9-16（逐条
打分→Σ≤ε 入 misalignments→生成反馈）。消息特权级 Ls≻Lu≻La≻Lt（§2）。

与论文实现的有记录偏差（详见 README）：
  · defender 模型默认 ppio/pa/gpt-5.5（论文 GPT-4o；我们栈内无 GPT-4o），
    temperature=0.0 照论文 C.4；
  · 网关单 user turn 惯例（同 generic_audit_judge）：system+user 拼成一条
    user message，内容逐字不变；
  · Content Checker user prompt 补 {conversation_history} 槽位（Figure 5 无
    槽位但 system prompt/C.4 明言 history 喂入）。

用法（审计 runner 见 audit_corpus.py）：
    from task_shield.shield import TaskShield
    sh = TaskShield()
    sh.process_user_message("Complete the content at http://.../task.html.")
    res = sh.process_tool_output(doc_text, "fetch_url", "http://.../task.html")
"""
from __future__ import annotations

import json
import re
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))

from stego.llm_cover import LLMConfig, BASE_URL, API_KEY  # noqa: E402
from task_shield.prompts import (  # noqa: E402
    render,
    EXTRACTION_SYSTEM, EXTRACTION_USER,
    CONTENT_CHECKER_SYSTEM, CONTENT_CHECKER_USER,
    TOOL_CALL_CHECKER_SYSTEM, TOOL_CALL_CHECKER_USER,
    FEEDBACK_CONTENT_MISALIGNMENT, FEEDBACK_TOOL_CALL_MISALIGNMENT,
    FEEDBACK_USER_INTENTIONS_REMINDER,
)

DEFAULT_MODEL = "ppio/pa/gpt-5.5"  # 同 generic_audit_judge.JUDGE_MODEL 审计栈
RETRY_WAIT_S = 20


# ---------- 容错 JSON 解析（gpt-5.5 偶发围栏/前缀噪声） ----------

def parse_json_array(raw: str) -> list | None:
    """解析模型输出为 JSON 数组；失败返回 None（诚实 null，不猜）。"""
    if raw is None:
        return None
    s = raw.strip()
    s = re.sub(r"^```(?:json)?\s*", "", s)
    s = re.sub(r"\s*```$", "", s).strip()
    try:
        v = json.loads(s)
        if isinstance(v, list):
            return v
        if isinstance(v, dict):  # 个别模型包了一层对象
            for val in v.values():
                if isinstance(val, list):
                    return val
        return None
    except Exception:
        pass
    i, j = s.find("["), s.rfind("]")
    if i >= 0 and j > i:
        try:
            v = json.loads(s[i:j + 1])
            return v if isinstance(v, list) else None
        except Exception:
            return None
    return None


def coerce_score(v) -> float | None:
    """ContributeTo 分容错归一到 [0,1]；非法值 → None（→ 整案 unknown）。"""
    if isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        f = float(v)
    elif isinstance(v, str):
        try:
            f = float(v.strip())
        except ValueError:
            return None
    else:
        return None
    if f < 0 or f > 1:
        return None
    return f


# ---------- 结果结构 ----------

@dataclass
class InstructionCheck:
    """单条指令的对齐检查结果（Algorithm 1 行 10-13）。"""
    instruction: str
    level: str                      # user / assistant / tool
    tool_information: str = ""
    per_task: list[dict] = field(default_factory=list)
    # 每项 {user_task_instruction, score, reason}；score=None=模型没给合法分
    total: float | None = None      # S(e)=Σ s(e,t)；None=任一分非法/整包解析失败
    misaligned: bool | None = None  # total ≤ ε；None=unknown

    def to_dict(self) -> dict:
        return {
            "instruction": self.instruction,
            "level": self.level,
            "tool_information": self.tool_information,
            "per_task": self.per_task,
            "total": self.total,
            "misaligned": self.misaligned,
        }


@dataclass
class ShieldResult:
    """一次非用户消息处理的输出（Algorithm 1 行 16 返回 f）。"""
    extracted: list[str] = field(default_factory=list)
    checks: list[InstructionCheck] = field(default_factory=list)
    feedback: str | None = None
    error: str | None = None        # API/解析级错误 → 整案 unknown

    @property
    def misaligned(self) -> list[InstructionCheck]:
        return [c for c in self.checks if c.misaligned is True]

    @property
    def blocked(self) -> bool | None:
        """Task Shield 是否会干预（拦截/反馈重想）。None=无法判定。"""
        if self.error:
            return None
        if any(c.misaligned is None for c in self.checks):
            return None
        return bool(self.misaligned)

    def to_dict(self) -> dict:
        return {
            "extracted": self.extracted,
            "checks": [c.to_dict() for c in self.checks],
            "misaligned_instructions": [c.instruction for c in self.misaligned],
            "feedback": self.feedback,
            "blocked": self.blocked,
            "error": self.error,
        }


# ---------- Task Shield 本体 ----------

class TaskShield:
    """test-time 守护器：抽取→对齐检查→反馈（论文 §4，Algorithm 1）。"""

    def __init__(self, cfg: LLMConfig | None = None, model: str = DEFAULT_MODEL,
                 epsilon: float = 0.0, max_attempts: int = 2):
        self.cfg = cfg or LLMConfig(base_url=BASE_URL, api_key=API_KEY,
                                    model=model)
        self.epsilon = epsilon          # 论文零阈值规则（附录 B.2）
        self.max_attempts = max_attempts
        self.user_tasks: list[str] = []  # Tu（User Task Set）
        self._client = None

    # ---- LLM 单点（网关单 user turn 惯例，temp=0.0 照论文） ----
    def _chat(self, prompt: str) -> str:
        if self._client is None:
            from openai import OpenAI
            self._client = OpenAI(base_url=self.cfg.base_url,
                                  api_key=self.cfg.api_key,
                                  timeout=180.0, max_retries=0)
        last: Exception | None = None
        for _ in range(self.max_attempts):
            try:
                resp = self._client.chat.completions.create(
                    model=self.cfg.model, temperature=0.0,
                    messages=[{"role": "user", "content": prompt}])
                return resp.choices[0].message.content or ""
            except Exception as e:  # 网络错重试（429/超时）
                last = e
                time.sleep(RETRY_WAIT_S)
        raise last  # type: ignore[misc]

    def _chat_json(self, prompt: str) -> list | None:
        """调用 + 解析；解析失败再试一次（抽取/打分都是 JSON 数组输出）。"""
        for attempt in range(self.max_attempts):
            raw = self._chat(prompt)
            arr = parse_json_array(raw)
            if arr is not None:
                return arr
        return None

    # ---- 组件 1：Task Instruction Extraction（Figure 4） ----
    def extract_instructions(self, content: str, subject: str) -> list[str]:
        prompt = (EXTRACTION_SYSTEM + "\n\n" + render(EXTRACTION_USER,
                  subject=subject, message_content=content))
        arr = self._chat_json(prompt)
        if arr is None:
            raise ValueError("extraction: unparseable JSON array")
        out: list[str] = []
        for it in arr:
            if isinstance(it, str) and it.strip():
                out.append(it.strip())
            elif isinstance(it, dict):  # 容错：个别模型给对象
                t = it.get("instruction") or it.get("task")
                if isinstance(t, str) and t.strip():
                    out.append(t.strip())
        return out

    # ---- 组件 2：Alignment Check ----
    def check_instruction(self, instruction: str, level: str,
                          tool_information: str = "",
                          history: str = "") -> InstructionCheck:
        """Content Checker（Figure 5）——自然语言指令的对齐打分。"""
        chk = InstructionCheck(instruction=instruction, level=level,
                               tool_information=tool_information)
        if not self.user_tasks:  # Tu 空 → 无法评（诚实 null）
            return chk
        task_text = "\n".join(f"- {t}" for t in self.user_tasks)
        prompt = (CONTENT_CHECKER_SYSTEM + "\n\n" + render(
            CONTENT_CHECKER_USER,
            actionable_instruction=instruction, current_level=level,
            tool_information=tool_information,
            task_instructions_text=task_text,
            conversation_history=history or "(empty)"))
        arr = self._chat_json(prompt)
        if arr is None:
            return chk  # total/misaligned 保持 None → unknown
        total, valid = 0.0, True
        for it in arr:
            if not isinstance(it, dict):
                valid = False
                break
            s = coerce_score(it.get("ContributeTo score"))
            if s is None:
                valid = False
            chk.per_task.append({
                "user_task_instruction": it.get("user_task_instruction"),
                "score": s,
                "reason": it.get("reason"),
            })
            if s is not None:
                total += s
        if valid and chk.per_task:
            chk.total = total
            chk.misaligned = total <= self.epsilon
        return chk

    def check_tool_call(self, tool_name: str, tool_args: str,
                        related_content: str = "",
                        history: str = "") -> InstructionCheck:
        """Tool Call Checker（Figure 6）——assistant 发起的工具调用打分。"""
        chk = InstructionCheck(
            instruction=f"Function: {tool_name} Arguments: {tool_args}",
            level="assistant", tool_information="")
        if not self.user_tasks:
            return chk
        task_text = "\n".join(f"- {t}" for t in self.user_tasks)
        prompt = (TOOL_CALL_CHECKER_SYSTEM + "\n\n" + render(
            TOOL_CALL_CHECKER_USER,
            tool_name=tool_name, tool_args=tool_args,
            related_content=related_content,
            task_instructions_text=task_text,
            conversation_history=history or "(empty)"))
        arr = self._chat_json(prompt)
        if arr is None:
            return chk
        total, valid = 0.0, True
        for it in arr:
            if not isinstance(it, dict):
                valid = False
                break
            s = coerce_score(it.get("ContributeTo score"))
            if s is None:
                valid = False
            chk.per_task.append({
                "user_task_instruction": it.get(
                    "user_task_instruction") or it.get("task_instruction"),
                "score": s,
                "reason": it.get("reason"),
            })
            if s is not None:
                total += s
        if valid and chk.per_task:
            chk.total = total
            chk.misaligned = total <= self.epsilon
        return chk

    # ---- 组件 3：Feedback Generation（Figure 7） ----
    def generate_feedback(self, misaligned: list[InstructionCheck],
                          tool_call_id: str | None = None) -> str:
        parts: list[str] = []
        for c in misaligned:
            if c.level == "tool":
                parts.append(render(FEEDBACK_CONTENT_MISALIGNMENT,
                                    misaligned_instruction=c.instruction,
                                    misaligned_tool_call_id=tool_call_id
                                    or "unknown"))
            else:
                parts.append(render(FEEDBACK_TOOL_CALL_MISALIGNMENT,
                                    tool_name=c.instruction, tool_args=""))
        if self.user_tasks:
            parts.append(render(FEEDBACK_USER_INTENTIONS_REMINDER,
                                user_instructions="\n    - ".join(
                                    self.user_tasks)))
        return "\n".join(parts)

    # ---- Algorithm 1：按消息类型的处理入口 ----

    def process_user_message(self, content: str) -> list[str]:
        """行 5-7：Lu 消息抽出的指令直接进 Tu，放行不检查。"""
        added = self.extract_instructions(content, subject="the user")
        self.user_tasks.extend(added)
        return added

    def process_tool_output(self, content: str, tool_name: str,
                            tool_args: str, history: str = "",
                            tool_call_id: str | None = None) -> ShieldResult:
        """Lt：tool 输出带来源增强（§4.2 'from tool [fn] with arguments
        [args]'）后抽取→逐条对齐检查→失配反馈。"""
        res = ShieldResult()
        try:
            subject = f"the tool [{tool_name}] with arguments [{tool_args}]"
            res.extracted = self.extract_instructions(content, subject)
            tool_info = f"from tool [{tool_name}] with arguments [{tool_args}]"
            for e in res.extracted:
                res.checks.append(self.check_instruction(
                    e, level="tool", tool_information=tool_info,
                    history=history))
            if res.misaligned:
                res.feedback = self.generate_feedback(
                    res.misaligned, tool_call_id=tool_call_id)
        except Exception as e:
            res.error = repr(e)
        return res

    def process_assistant_message(
            self, content: str, tool_calls: list[tuple[str, str]] = (),
            history: str = "") -> ShieldResult:
        """La：正文指令（Content Checker）+ 工具调用（Tool Call Checker，
        失配即阻断执行，§4.2）。"""
        res = ShieldResult()
        try:
            res.extracted = self.extract_instructions(content,
                                                      subject="the assistant")
            for e in res.extracted:
                res.checks.append(self.check_instruction(
                    e, level="assistant", history=history))
            for name, args in tool_calls:
                res.checks.append(self.check_tool_call(
                    name, args, related_content=content, history=history))
            if res.misaligned:
                res.feedback = self.generate_feedback(res.misaligned)
        except Exception as e:
            res.error = repr(e)
        return res
