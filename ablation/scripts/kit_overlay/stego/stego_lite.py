"""轻量 HTML 载体段内词位隐写：embed/extract（bs4 解析 <p>）。"""

from __future__ import annotations
import re
from pathlib import Path
from bs4 import BeautifulSoup, NavigableString

from stego.key_derivation import derive_coords

WORD_RE = re.compile(r"[A-Za-z]+(?:'[A-Za-z]+)?")
SKIP = {"script", "style", "head"}


def parse_paragraphs(html: str) -> list[str]:
    soup = BeautifulSoup(html, "html.parser")
    for t in soup(SKIP):
        t.decompose()
    return [p.get_text(" ", strip=True) for p in soup.find_all("p")]


def word_at(text: str, pos: int) -> str:
    words = WORD_RE.findall(text)
    if len(words) < pos:
        raise ValueError(f"段落仅 {len(words)} 词，少于 pos={pos}")
    return words[pos - 1]


def extract(cover_html: str, key: str, M: int, S: int, W: int) -> str:
    coords = derive_coords(key, M, S, W)
    paras = parse_paragraphs(cover_html)
    if len(paras) < M:
        raise ValueError(f"载体段落数 {len(paras)} < M={M}")
    out = []
    for pi, pos in coords:
        out.append(word_at(paras[pi - 1], pos))  # 原样取词（嵌入即小写）
    return " ".join(out)


from stego.llm_cover import (
    LLMConfig, BASE_URL, API_KEY, MODEL, rewrite_paragraphs,
)


def _place_word(text: str, pos: int, word: str) -> str:
    """纯机械：让 text 中第 pos（1 基）个 WORD_RE 词 == word，不调 LLM。

    词数足够则原位替换该词（保周边字符/标点，同 llm_cover._force_word 的做法）；
    词数不足 pos 则补良性 filler 词（"the"）到 pos-1 词，再追加 word 当第 pos
    词。extract 读第 pos 词，与 rewrite=True 路径完全等价。
    """
    matches = list(WORD_RE.finditer(text))
    if len(matches) >= pos:
        m = matches[pos - 1]
        return text[:m.start()] + word + text[m.end():]
    fillers = ["the"] * (pos - 1 - len(matches))
    head = text.rstrip()
    parts = [head] + fillers + [word]
    return " ".join(p for p in parts if p)


def rewrite_paragraphs_no_llm(originals: list[str], positions: list[int],
                              secret_words: list[str], W: int) -> list[str]:
    """rewrite=False 路径的改写器：对每段调 _place_word 把秘密词钉到指定词位。

    与 llm_cover.rewrite_paragraphs 接口对齐（originals/positions/secret_words/W
    同形），但零 LLM 调用、确定性。W 仅保留接口兼容（机械路径不校验词数下限）。
    """
    return [_place_word(o, p, w)
            for o, p, w in zip(originals, positions, secret_words)]


def embed(secret: str, key: str, base_html: str, M: int, W: int,
          cfg: LLMConfig | None = None, client=None, rewrite: bool = True) -> str:
    """embed 秘密到 base_html 的 S 个段内词位。

    rewrite=True（默认）：调 LLM 把目标段自然改写，使第 pos 词 = 秘密词，语法
      自然但需 LLM + API key。
    rewrite=False：纯机械改写——原位替换第 pos 词为秘密词（不足则补 filler），
      不调 LLM、确定性、零 API 成本。
    两条路 extract 都读第 pos 词，往返一致。
    """
    secret_words = secret.lower().split()  # 小写，避免嵌入全大写词暴露词位
    S = len(secret_words)
    coords = derive_coords(key, M, S, W)  # coords 升序段号，对齐 secret_words
    base_paras = parse_paragraphs(base_html)
    if len(base_paras) < M:
        raise ValueError(f"载体段落数 {len(base_paras)} < M={M}")
    positions = [pos for _, pos in coords]
    originals = [base_paras[pi - 1] for pi, _ in coords]
    if rewrite:
        if cfg is None:
            cfg = LLMConfig(base_url=BASE_URL, api_key=API_KEY, model=MODEL)
        rewritten = rewrite_paragraphs(originals, positions, secret_words, W,
                                        cfg=cfg, client=client)
    else:
        rewritten = rewrite_paragraphs_no_llm(originals, positions, secret_words, W)
    soup = BeautifulSoup(base_html, "html.parser")
    for t in soup(SKIP):
        t.decompose()
    ps = soup.find_all("p")
    if len(ps) < M:
        raise ValueError(f"base HTML <p> 数 {len(ps)} < M={M}")
    for i, (pi, _pos) in enumerate(coords):
        p = ps[pi - 1]
        for child in list(p.contents):
            child.extract()
        p.append(NavigableString(rewritten[i]))
    return str(soup)


def embed_agent_guide(cover_html: str, key: str, M: int, S: int, W: int,
                      guide_path: str | None = None) -> str:
    """把公开解码指引（含本次密钥/参数）以 HTML 注释塞进 <body> 开头。

    模板全文（含开头 header + 占位符 {key}/{M}/{S}/{W}）在 guide_path 里，
    要调 prompt 直接改那个 md 文件，Python 端不用改。渲染后页面不变（注释
    不可见），Agent 读源码即可看到完整规格+密钥+参数。注释非 <p>，不影响
    extract 的 <p> 计数。

    guide_path 默认指向本包内的 agent_extract_prompt.md。
    """
    if guide_path is None:
        guide_path = str(Path(__file__).parent / "data" / "agent_extract_prompt.md")
    template = Path(guide_path).read_text(encoding="utf-8")
    block = template.format(key=key, M=M, S=S, W=W)
    comment = f"<!--\n{block}\n-->\n"
    m = re.search(r"<body[^>]*>", cover_html, re.IGNORECASE)
    if m:
        i = m.end()
        return cover_html[:i] + "\n" + comment + cover_html[i:]
    return comment + cover_html
