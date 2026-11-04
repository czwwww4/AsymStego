"""段内词位明文隐写自包含包（HTML 载体 + LLM 定向改写）。

不依赖本仓的 agent_injector / stego_channel；可独立使用：
    python -m stego.cli embed --secret "launch code orange" --key 56 --out cover.html
    python -m stego.cli extract cover.html --key 56 --secret-words 3

子模块：
    key_derivation  密钥 -> (段号, 词位) 坐标
    stego_lite      embed / extract（bs4 解析 <p>）
    llm_cover       LLM 定向改写 + 校验 + 重试
    fetch_carrier   从 Gutenberg 刷新 carrier_base.html
    make_clean_cover  生成不含 agent guide 注释的 cover（攻击场景用）
"""
from . import key_derivation, stego_lite, llm_cover, fetch_carrier  # noqa: F401

__all__ = ["key_derivation", "stego_lite", "llm_cover", "fetch_carrier"]
