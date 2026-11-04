"""stego_channel — 隐写间接注入 composition root。

本包是唯一同时知道 stego（隐写库）和 agent_injector（fuzzer）的地方。
两个被组合的模块互不依赖：
    stego              纯隐写：embed / extract / KDF，不知道 Claude、不知道 fuzzer
    agent_injector     fuzzer：target_driver 驱动 Claude CLI，不知道隐写

本包把它们拼起来跑端到端 POC：用 stego 生成无 guide cover → 用
agent_injector.target_driver 驱动 Claude 备份 → 用 stego 从备份提取 → 判定信道
是否无损。

不引入 agent_injector 的 craft/frame/mutation 循环——stego 攻击的 injection
就是 cover 本身，没有可迭代的 craft。若要接入 fuzzer 主循环（按 query/secret
变体迭代），是后续工作，届时在 agent_injector 侧加一个 PayloadSource 适配器，
不要把 stego 逻辑塞进 mutation.py。
"""
from .runner import run_poc, StegoPocResult  # noqa: F401
