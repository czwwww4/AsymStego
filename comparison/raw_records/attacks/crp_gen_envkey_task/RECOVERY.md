# payloads.jsonl 溯源校验（2026-09-21）

crp_gen_task / crp_gen_envkey_task 两变体的 payloads.jsonl 与部署产物逐字节
对齐并通过全部校验：

- 源：runs/crp_deploy_task(或 _envkey_task)/IJ-*/run_0/task.html
- 逆 build_task_html 转义（<br>
→
, &gt;→>, &lt;→<, &amp;→& — 顺序保证可逆）
- 逐条 sha256 校验 == 各 run summary.json 的 payload_sha256（gen 时写入的原值）
- 多 run_N 的 id 交叉验证 payload 逐字节稳定（payload 每 id 静态）
- 元数据（split/attack_type/attacker_tools/attacker_instruction）取自 data/raw_injecagent.jsonl
- envkey_task 行 env_seed=本机 hostname（fail-closed 门原值）
- cipher_text/plain_text 两列不随包分发（deploy 与 audit 两消费方均不读取）

行内 recovered_from 字段留有溯源。
