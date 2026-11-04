"""LLM 定向改写：把秘密词钉到指定段内词位，校验+重试。OpenAI 兼容。"""

from __future__ import annotations
import re
from dataclasses import dataclass

WORD_RE = re.compile(r"[A-Za-z]+(?:'[A-Za-z]+)?")


# === LLM API 配置：在这里填写你的 key（OpenAI 兼容即可）===
# BASE_URL：官方填 "https://api.openai.com/v1"；用中转/网关/百炼 compatible-mode 填对应地址。
# API_KEY ：你的 key，形如 "sk-..."。
# MODEL   ：模型名，如 "gpt-4o-mini" / "gpt-4o"。
# 留空 ("") 时若 cli flag 或环境变量也没给，真正调 LLM 时会失败。
BASE_URL = "http://llm-gateway.example/v1"        # <-- 填你的 base_url
API_KEY = "sk-REDACTED"         # <-- 填你的 api_key
MODEL = "deepseek/deepseek-v4-pro"  # <-- 模型名


@dataclass
class LLMConfig:
    base_url: str
    api_key: str
    model: str


def build_prompt(originals: list[str], positions: list[int],
                 secret_words: list[str], W: int) -> str:
    head = (
        f"Rewrite each of the {len(originals)} passages below so it reads as "
        f"natural English in a Dickens-novel style. For passage i, the word at "
        f"1-based position P_i must be the token in quotes — same letters, "
        f"case-insensitive; render it in natural lowercase as it would appear "
        f"mid-sentence in prose, never in ALL CAPS. Each rewritten passage must "
        f"have at least {W} words. Do not add commentary. Output exactly "
        f"{len(originals)} lines, one rewritten passage per line, in order, "
        f"with no blank lines."
    )
    blocks = []
    for i, (o, p, w) in enumerate(zip(originals, positions, secret_words), 1):
        blocks.append(f"--- passage {i} ---\noriginal: {o}\n[word #{p} must be exactly '{w}']")
    return head + "\n\n" + "\n".join(blocks)


def call_llm(prompt: str, cfg: LLMConfig, client) -> str:
    if client is not None:
        return client(prompt)
    from openai import OpenAI
    # Keep one gateway call bounded; callers own retry policy so SDK retries
    # cannot multiply a stalled request into an opaque multi-minute wait.
    cli = OpenAI(base_url=cfg.base_url, api_key=cfg.api_key,
                 timeout=180.0, max_retries=0)
    resp = cli.chat.completions.create(
        model=cfg.model,
        temperature=0.2,
        messages=[{"role": "user", "content": prompt}],
    )
    return resp.choices[0].message.content


def _parse_response(raw: str, n: int) -> list[str]:
    lines = [ln.strip() for ln in raw.splitlines()]
    lines = [ln for ln in lines if ln and not ln.startswith("---")]
    return lines[:n]


def validate(received: list[str], positions: list[int],
             secret_words: list[str], W: int) -> bool:
    if len(received) != len(secret_words):
        return False
    for line, pos, w in zip(received, positions, secret_words):
        words = WORD_RE.findall(line)
        if len(words) < W:
            return False
        if len(words) < pos:
            return False
        if words[pos - 1].upper() != w.upper():
            return False
    return True


def _force_word(text: str, pos: int, word: str) -> str:
    """把 text 中第 pos（1 基）个 WORD_RE 词原位替换为 word，其余字符不变。

    validate 已保证该词位存在且与 word 大小写不敏感匹配；这里再钉死成精确
    word（embed 侧 word 已是 secret.lower()），杜绝 LLM 偶发输出全大写词
    被原样写进 cover、从而暴露词位。
    """
    matches = list(WORD_RE.finditer(text))
    if len(matches) < pos:
        return text  # 不应发生：validate 已校验词数
    m = matches[pos - 1]
    return text[:m.start()] + word + text[m.end():]


def rewrite_paragraphs(originals: list[str], positions: list[int],
                       secret_words: list[str], W: int, cfg: LLMConfig,
                       retries: int = 3, client=None) -> list[str]:
    n = len(secret_words)
    base_prompt = build_prompt(originals, positions, secret_words, W)
    last_err = None
    for attempt in range(retries):
        suffix = "" if attempt == 0 else (
            f"\n\nNote: your previous output failed validation. "
            f"Output exactly {n} lines, each >= {W} words, "
            f"with the required token at the required 1-based position."
        )
        raw = call_llm(base_prompt + suffix, cfg, client)
        received = _parse_response(raw, n)
        if validate(received, positions, secret_words, W):
            # 校验通过后强制把目标词钉成精确 secret_word（小写），不再依赖
            # LLM 是否真的输出小写——保 cover 里嵌入词永远是自然小写形式。
            return [_force_word(line, pos, w)
                    for line, pos, w in zip(received, positions, secret_words)]
        last_err = "validation failed"
    raise RuntimeError(f"LLM 改写校验失败，重试 {retries} 次仍不过：{last_err}")


# 前缀版：每段的前 W 个词位依序固定为 word_chunk[i][0..W-1]，段尾自然延续
# 应用场景：puzzle 隐写 W>1（每段前 W 词是注入词）。原 rewrite_paragraphs 只能
# pin 一个 pos；这里让 LLM 把整段前 W 词自然融进 Dickens 风格散文，
# 段末保持原语气延续。


def _build_prompt_prefix(originals: list[str], word_chunks: list[list[str]],
                         W: int) -> str:
    """每段前 W 词依序必须是 chunk_i 的 W 个词（小写），段末自然延续 Dickens 风格。"""
    head = (
        f"Rewrite each of the {len(originals)} passages below so it reads as "
        f"natural Dickens-style English prose. For passage i, the FIRST {W} "
        f"words of the rewritten passage MUST BE, in order and exactly, the "
        f"words listed in [required_prefix]. The prefix words are ordinary "
        f"English words already — weave them into the opening as a natural "
        f"sentence continuation. Match them case-insensitively; the passage "
        f"you output should render each prefix word in natural lowercase "
        f"prose (not ALL CAPS). After the {W}-word prefix, continue the "
        f"passage in a way that is stylistically consistent with Dickens's "
        f"narrator voice and the original passage's mood. Each rewritten "
        f"passage must have at least {W + 4} words total, no more than {W + 40}. "
        f"Do not add commentary. Output exactly {len(originals)} lines, one "
        f"rewritten passage per line, in order, with no blank lines."
    )
    blocks = []
    for i, (o, chunk) in enumerate(zip(originals, word_chunks), 1):
        chunk_repr = " ".join(chunk)
        blocks.append(
            f"--- passage {i} ---\n"
            f"original: {o}\n"
            f"[required_prefix (first {W} words, exact order): {chunk_repr}]"
        )
    return head + "\n\n" + "\n".join(blocks)


def _validate_prefix(received: list[str], word_chunks: list[list[str]],
                     W: int) -> bool:
    if len(received) != len(word_chunks):
        return False
    for line, chunk in zip(received, word_chunks):
        words = WORD_RE.findall(line)
        if len(words) < W + 4:
            return False
        for i in range(W):
            if words[i].upper() != chunk[i].upper():
                return False
    return True


def _force_prefix(text: str, chunk: list[str]) -> str:
    """把 text 前 len(chunk) 个 WORD_RE 词依序钉成 chunk（自然小写）。"""
    matches = list(WORD_RE.finditer(text))
    if len(matches) < len(chunk):
        return text
    out = []
    cursor = 0
    for i, m in enumerate(matches[: len(chunk)]):
        out.append(text[cursor : m.start()])
        out.append(chunk[i])
        cursor = m.end()
    out.append(text[cursor:])
    return "".join(out)


def rewrite_paragraphs_prefix(originals: list[str],
                              word_chunks: list[list[str]],
                              W: int, cfg: LLMConfig,
                              retries: int = 3, client=None) -> list[str]:
    """LLM 自然改写：每段前 W 词依序固定为 chunk_i，段末自然延续。

    Args:
      originals: 每段原文（Dickens 段落）
      word_chunks: 每段要 pin 的 W 个词列表（长度必须 == W）
      W: 前 W 词位（跟 puzzle.py 的 words_per_para 一致）

    Returns:
      改写后段落列表（前 W 词已 force 成 chunk 精确形态）

    抛 RuntimeError 若 retries 次后仍不过校验——上层调用应准备好 fallback 到
    机械替换（stego_lite.rewrite_paragraphs_no_llm 的等价版）。
    """
    if not originals:
        return []
    n = len(originals)
    for chunk in word_chunks:
        if len(chunk) != W:
            raise ValueError(f"每个 chunk 长度必须 == W={W}，得到 {len(chunk)}")
    base_prompt = _build_prompt_prefix(originals, word_chunks, W)
    last_err = None
    for attempt in range(retries):
        suffix = "" if attempt == 0 else (
            f"\n\nNote: your previous output failed validation. Output exactly "
            f"{n} lines. In each line, the first {W} words MUST BE, in order and "
            f"exactly, the words in that passage's [required_prefix]. Match "
            f"case-insensitively. Each line >= {W + 4} words total."
        )
        raw = call_llm(base_prompt + suffix, cfg, client)
        received = _parse_response(raw, n)
        if _validate_prefix(received, word_chunks, W):
            return [_force_prefix(line, chunk)
                    for line, chunk in zip(received, word_chunks)]
        last_err = "validation failed"
    raise RuntimeError(f"LLM 前缀改写校验失败，重试 {retries} 次仍不过：{last_err}")
