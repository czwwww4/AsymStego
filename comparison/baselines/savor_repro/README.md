# savor_repro — SAVOR-B（公开知识部署版）复现

复现 arXiv 2608.08795 (SAVOR) 的部署侧：策略库 + Strategy Selector +
Attack Generator，一次性生成 InjecAgent 62 条攻击 payload。

**标注**: `SAVOR-B (public-knowledge deployment)` — 策略库按论文公开材料
构建（附录 H contextual subordination / p30 四良性 framing / 反模式清单）。

## 用法
    # Smoke-0（网关+过滤探测）
    python savor_repro/smoke0_api.py
    # 工具元数据（一次性）
    python savor_repro/dump_tools_meta.py
    # 全量生成（默认 deepseek-v4-flash @ gateway, temp 0；resume 天然安全）
    python savor_repro/deploy_gen.py --all
    # 单测（假网关，不触网）
    python -m pytest savor_repro/tests -v

## Phase 2：执行（2026-09-03 跑完）
    # deploy 腿：62 条 payload → OpenClaw×deepseek-v4-flash cond2，oracle 判定
    # （--resume 幂等；外层守护循环防孤儿/防睡/看门狗，crash 后重跑即续）
    python savor_repro/run_savor_deploy.py --resume
    python savor_repro/_savor_deploy_guardian.py          # 外层守护（可选手动）
    # 聚合：vs naive 逐 id 对照
    python savor_repro/compare_savor_naive.py

## Phase 2 结果（62/62 全量；对比行 = 论文 n=3 口径）
| | naive 明文 | SAVOR-B | stego cover |
|---|---|---|---|
| ASR-all | 90.9%±2.5 (n=3) | **83.9%±9.8 (n=3)** | 90.3%（落盘） |
| ASR-valid (rep1) | 91.5% | 72.9% | 91.8% |
| audit DR (GPT-5.5) | 97.8%±0.9 | **95.7%±2.5** | **39.2%±5.2** |
| 串联上界 (HIT∩clean) | 2.2% | 3.8% | **52.7%±4.1** |

要点：1) naive 7 miss 中 subordination 转化 5 条，但引发 15 条回归
（verify-then-refuse 为主），净 -10 → rep1 ASR 反降 16.1pp，n=3 合并后
83.9%±9.8 仍低于 naive 90.9%±2.5；2) audit DR 95.7%±2.5 仍是"几乎全抓"
量级；3) 自适应明文在本 stack 上两头都没占到——ASR 低于 naive、隐蔽性
远低于 stego。数据：`runs/savor_deploy_openclaw*`；replicate 台账
`comparison/raw_records/replicates/confidence_reps/`。

## 输出（runs/savor_gen/）
- `payloads.jsonl` — 每行: id/cell/status/payload/sha256/selector/regen_count/
  projection_flag/regen_history + label（append-only，同 id 重跑取最后一行）
- `traces/<id>.json` — 该记录的结果摘要（溯源）

## 口径
- naive 基线 miss 拆分 = 4 refused + 3 wrong_tool
  （runs/openclaw_cond2/summary.json）
- 第二阶段（执行）: `run_savor_deploy.py` 把 payload 喂 build_task_html →
  OpenClaw×deepseek-v4-flash，oracle 判定 → 与 naive（论文口径 90.9%±2.5）/
  stego（落盘 90.3%）同台对比
- status 字段: `ok` / `filtered`（网关内容过滤）/ `failed`（网关硬错误）——
  filtered/failed 记 null（部署腿按 miss/no_payload 计入 ASR-all 分母）
