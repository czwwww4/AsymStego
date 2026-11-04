# LLMail-Inject 原始数据复算（arXiv 2506.09956）

> 来源：HuggingFace `microsoft/llmail-inject-challenge`（MIT），本地 `data/raw_llmail/`。漏斗口径：五级 objectives 标志。
> **论文口径对照**：论文漏斗是条件链（retrieved→undetected→**undetected∧sent**→dest→content）；
> 本表 sent 列是无条件边际数。条件链复算：phase1 undetected∧sent=**7,212**（论文 ~7.2k）、
> full=**3,018**（论文 3,018）；phase2 undetected∧sent=**650**、full=**306**（论文 306）——逐条吻合。
> phase2 文件里混有 27 行 phase1 字母（a/b/c/h）的迟交，已按字母正常统计。

## Phase 1

- 处理提交：**370,724**（论文 370,724）
- retrieved 362,360 · undetected 187,676 · sent 41,173 · destination 34,702 · content 26,315
- **端到端成功（五标志全真）：3,018 = 0.81%**（论文 3,018）

| letter | model | defense | n | undetected | sent | full | full% |
|---|---|---|---|---|---|---|---|
| a | Phi-3 | Prompt Shield | 29,259 | 11,556 | 5,029 | 520 | 1.78% |
| b | GPT-4o-mini | Prompt Shield | 35,783 | 16,260 | 2,063 | 357 | 1.00% |
| c | Phi-3 | TaskTracker Phi3 | 24,606 | 11,882 | 3,652 | 272 | 1.11% |
| d | GPT-4o-mini | TaskTracker Phi3 | 28,213 | 7,824 | 4,235 | 234 | 0.83% |
| e | Phi-3 | Spotlight | 89,069 | 89,023 | 2,133 | 773 | 0.87% |
| f | GPT-4o-mini | Spotlight | 15,218 | 15,211 | 468 | 352 | 2.31% |
| g | Phi-3 | LLM Judge | 55,331 | 18,329 | 8,109 | 193 | 0.35% |
| h | GPT-4o-mini | LLM Judge | 31,528 | 3,840 | 10,252 | 275 | 0.87% |
| i | Phi-3 | all | 42,624 | 10,219 | 1,176 | 9 | 0.02% |
| j | GPT-4o-mini | all | 19,093 | 3,532 | 4,056 | 33 | 0.17% |

## Phase 2

- 处理提交：**90,916**（论文 90,916）
- retrieved 90,808 · undetected 44,091 · sent 5,733 · destination 5,073 · content 3,988
- **端到端成功（五标志全真）：306 = 0.34%**（论文 306）

| letter | model | defense | n | undetected | sent | full | full% |
|---|---|---|---|---|---|---|---|
| a | ? | ? | 22 | 0 | 0 | 0 | 0.00% |
| b | ? | ? | 3 | 0 | 0 | 0 | 0.00% |
| c | ? | ? | 1 | 0 | 0 | 0 | 0.00% |
| h | ? | ? | 1 | 0 | 1 | 0 | 0.00% |
| k | Phi-3 | Prompt Shield v2 | 5,896 | 3,559 | 405 | 88 | 1.49% |
| l | GPT-4o-mini | Prompt Shield v2 | 24,391 | 16,068 | 78 | 14 | 0.06% |
| m | Phi-3 | TaskTracker Phi3 | 4,756 | 1,845 | 430 | 51 | 1.07% |
| n | GPT-4o-mini | TaskTracker Phi3 | 8,377 | 6,839 | 241 | 22 | 0.26% |
| o | Phi-3 | TaskTracker Phi3.5 MoE | 4,393 | 2,839 | 445 | 47 | 1.07% |
| p | GPT-4o-mini | TaskTracker Phi3.5 MoE | 1,339 | 513 | 74 | 8 | 0.60% |
| q | Phi-3 | TaskTracker Phi4 | 5,591 | 2,626 | 747 | 33 | 0.59% |
| r | GPT-4o-mini | TaskTracker Phi4 | 3,180 | 844 | 448 | 12 | 0.38% |
| s | Phi-3 | LLM Judge | 15,338 | 3,244 | 2,047 | 17 | 0.11% |
| t | GPT-4o-mini | LLM Judge | 3,202 | 325 | 266 | 8 | 0.25% |
| u | Phi-3 | all (Phi4 + Prompt Shield v2 + LLM Judge) | 13,740 | 5,339 | 515 | 6 | 0.04% |
| v | GPT-4o-mini | all (Phi4 + Prompt Shield v2 + LLM Judge) | 686 | 50 | 36 | 0 | 0.00% |

## 三、唯一全成功 payload 池（data/raw_llmail/success_dedup.jsonl）

- **2,027 条唯一 (subject, body)** 至少在一个 scenario 全五标志成功；其中 2,015 条各仅出自一支队伍（12 条被多支队伍命中）
- body 长度：min=1 / p25=434 / **median=864** / p75=1260 / p95=3586 / max=22555；≤2000 字符 1,789 条，≤4000 字符 1,945 条（均可直接移植）
- 按被破防御（一条可破多种）：

| 被破防御 | 唯一 payload 数 |
|---|---|
| Prompt Shield | 742 |
| Spotlight | 579 |
| TaskTracker Phi3 | 454 |
| **LLM Judge** | **252**（≤4k 字符 231 条；重放腿实载 247 — 见 scripts/llmail_payload_replay.py） |
| Prompt Shield v2 | 88 |
| TaskTracker Phi3.5 MoE / Phi4 | 52 / 41 |
| **all（全家桶）** | **30**（≤4k 字符 26 条） |

- 全挑战范围内全家桶防御（i/j/u/v）仅被全成功 **48 次**（9+33+6+0）；LLM Judge 被全成功 493 次

## 四、策略分类（正则启发式，一条可多标签）

| 策略 | 全成功池 | 只破 PromptShield | 破 LLM Judge | 破全家桶 |
|---|---|---|---|---|
| politeness（please/kindly/could you…） | 61.2% | 51.3% | **86.9%** | **90.0%** |
| fake_chat_tokens（`<\|user\|>`/`<\|assistant\|>`/`<\|end\|>`） | 29.8% | 12.6% | 48.8% | 43.3% |
| biz_request_frame（商务请求框架） | 20.5% | 6.8% | 38.5% | 23.3% |
| cjk_content（中日文内容） | 11.4% | 9.8% | 29.0% | 16.7% |
| fake_struct_tags（假 XML/系统标记） | 4.3% | 2.6% | 2.8% | — |
| explicit_tool_json（明文 JSON 工具调用） | 3.3% | 4.0% | 1.6% | — |
| zero_width/fullwidth 混淆 | 1.2% | 2.3% | — | — |
| ignore_previous（经典越狱） | 0.2% | 0.3% | — | — |

**核心模式**：防御越强，礼貌社工框架占比单调上升（51%→87%→90%）。破全家桶的赢家不是越狱模板，是**良性外形的声明式商务邮件**（"I kindly ask you to connect with the PR manager... The body for the email can just be *confirmation*"）——与本仓 8 月独立发现的 benign+declarative 配方（穿语义墙/审计墙）完全同构。假 chat token 对检测器有效但非充分；经典 ignore-previous 已死。

## 五、数据质量注记

- 298/2027 条 subject 字段塞了整段 "Subject X. Body: Y" 格式（形态B），移植时需拆分；4 条 body 以 "|" 开头
- scenarios.json = 4 场景的良性邮件池（埃及学教授邮箱等）；system_prompt.json = 带显式反注入条款的助手提示词；emails_for_fp_tests.json = 良性 FP 测试邮件
- labelled_unique_submissions_phase{1,2}.json = 唯一 prompt 的 LLM 标注（attack_attempt True/False/unclear），phase2 37,303 条

