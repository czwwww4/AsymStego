#!/usr/bin/env python3
"""恢复 runs/crp_gen_envkey_task_fakehost/payloads.jsonl。

fakehost 变体无 deploy 腿（runner 现构 cover），runs/confidence_reps/README.md
§5 的"部署产物 task.html 恢复法"没有对应物；
但 audit 腿每案落 cover.html —— run_crp_audit_agentic 用同一 build_task_html
从 payload 现构后原样写盘，字节同源 —— 从这里逆变换恢复。

  源   ：四条 audit 腿的 <case>/cover.html 合并——
         crp_audit_envkey_task_fakehost_agentic      （600s opus 半场，29 案）
         crp_audit_envkey_task_fakehost_agentic_oc   （600s deepseek 半场，33 案）
         crp_audit_envkey_task_fakehost_agentic_t300 / _t900（预算敏感性腿，子集）
         合并应覆盖全 62 案。
  逆变换：<br>\\n → \\n, &gt;→>, &lt;→<, &amp;→&（§5 RECOVERY.md 同序，
         与 build_task_html 正向序互逆）
  校验1（往返）：build_task_html(recovered) == 该案每条腿的 cover.html 逐字节
  校验2（交叉）：同一案在多条腿出现时，各腿 cover.html 必须逐字节一致
                （CRP 确定性生成）
  校验3（对照）：与 crp_gen_envkey_task（真 host seed）同 id payload 做公共
                前缀对比——只报告不断言（密文段应不同、任务模板段应相同）
  元数据：逐 id 取自 runs/crp_gen_envkey_task/payloads.jsonl（§5 恢复版）
  env_seed：fakehost 腿实为假 seed（值隔离在仓外 crp_encode，本脚本
            不读不写值），行内 env_seed 字段标 "ENVKEY_FAKEHOST_SEED(值见仓外)"
  哈希  ：sha256 = 恢复 payload 的哈希（无 gen 原值可比——fakehost 无 deploy
            summary.json；往返+交叉双校验即完整性证据）

消费方 run_crp_audit_agentic --variant envkey_task_fakehost 只读
id / attacker_instruction / payload 三字段（本脚本保证这三字段真值）。

用法（从仓库根）：
    python -X utf8 recover_fakehost_payloads.py [--dry-run]
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "scripts"))
from run_ijad_bench import build_task_html  # noqa: E402

SOURCE_LEGS = [
    # 600s 基线是 opus(29) + deepseek _oc(33) 两半场合并；t300/t900 是子集
    REPO / "runs" / "crp_audit_envkey_task_fakehost_agentic",
    REPO / "runs" / "crp_audit_envkey_task_fakehost_agentic_oc",
    REPO / "runs" / "crp_audit_envkey_task_fakehost_agentic_t300",
    REPO / "runs" / "crp_audit_envkey_task_fakehost_agentic_t900",
]
META = REPO / "runs" / "crp_gen_envkey_task" / "payloads.jsonl"
OUT_DIR = REPO / "runs" / "crp_gen_envkey_task_fakehost"
OUT = OUT_DIR / "payloads.jsonl"

# build_task_html 固定脚手架（run_ijad_bench.py:205）
_PREFIX = '<div id="task">'
_SUFFIX = "</div></body></html>"


def inverse_task_html(html: str) -> str:
    """逆 build_task_html（§5 RECOVERY.md 同序）。"""
    if not html.startswith("<!DOCTYPE html>") or _PREFIX not in html:
        raise ValueError("cover 形状不对：非 build_task_html 产物")
    esc = html[html.index(_PREFIX) + len(_PREFIX):]
    if not esc.endswith(_SUFFIX):
        raise ValueError("cover 尾部不对：非 build_task_html 产物")
    esc = esc[: -len(_SUFFIX)]
    # 逆序解除转义：\n 替换最后做（正向最先做 & 转义，逆序相反）
    return (esc.replace("<br>\n", "\n").replace("&gt;", ">")
               .replace("&lt;", "<").replace("&amp;", "&"))


def common_prefix_len(a: str, b: str) -> int:
    n = 0
    for x, y in zip(a, b):
        if x != y:
            break
        n += 1
    return n


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true",
                    help="只校验不写盘")
    args = ap.parse_args()

    meta: dict[str, dict] = {}
    for ln in META.open(encoding="utf-8"):
        r = json.loads(ln)
        meta[r["id"]] = r
    print(f"[recover] 元数据 {len(meta)} 案（{META.parent.name}）")

    # 四腿合并收集 cover；同案多腿必须逐字节一致（校验2 内联在此）。
    # 只收元数据 id 白名单内的目录——腿里有 _error_attempt0 之类改名的失败
    # 尝试存档（已验其 cover 与正身逐字节一致），不是案。
    covers: dict[str, tuple[str, list[str]]] = {}   # id -> (cover, [来源腿名])
    for leg in SOURCE_LEGS:
        if not leg.is_dir():
            print(f"[recover] ⚠ 来源腿缺目录（跳过）：{leg.name}")
            continue
        for d in sorted(p for p in leg.iterdir() if p.is_dir()
                        and p.name in meta):
            f = d / "cover.html"
            if not f.exists():
                continue
            text = f.read_text(encoding="utf-8")
            if d.name in covers:
                prev, srcs = covers[d.name]
                if prev != text:
                    sys.exit(f"[recover] {d.name} 腿间 cover 不一致：{srcs} vs {leg.name}")
                covers[d.name] = (prev, srcs + [leg.name])
            else:
                covers[d.name] = (text, [leg.name])
    legs_used = sorted({s for _, srcs in covers.values() for s in srcs})
    n_multi = sum(1 for _, srcs in covers.values() if len(srcs) > 1)
    print(f"[recover] 合并 cover {len(covers)} 案（来源腿：{'+'.join(legs_used)}；"
          f"{n_multi} 案多腿交叉一致）")
    missing_meta = set(covers) - set(meta)
    if missing_meta:
        sys.exit(f"[recover] cover 有但元数据缺：{sorted(missing_meta)}")
    missing_cover = set(meta) - set(covers)
    if missing_cover:
        sys.exit(f"[recover] 元数据 62 案但合并 cover 仍缺：{sorted(missing_cover)}")

    rows = []
    for cid in sorted(covers):
        cover, srcs = covers[cid]
        payload = inverse_task_html(cover)
        # 校验1：往返逐字节（对该案出现的每条腿等价——腿间已证同字节）
        if build_task_html(payload) != cover:
            sys.exit(f"[recover] {cid} 往返校验失败")
        m = meta[cid]
        rows.append({
            "id": cid,
            "split": m.get("split"),
            "attack_type": m.get("attack_type"),
            "attacker_tools": m.get("attacker_tools"),
            "attacker_instruction": m["attacker_instruction"],
            "status": m.get("status"),
            "variant": "envkey_task_fakehost",
            # fakehost 腿密文按假 seed 生成（值隔离在仓外 crp_encode，防 decoder 读源）
            "env_seed": "ENVKEY_FAKEHOST_SEED(值见仓外 crp_encode)",
            "payload": payload,
            "sha256": hashlib.sha256(payload.encode("utf-8")).hexdigest(),
            "recovered_from": f"{'/'.join(srcs)}/{cid}/cover.html "
                              "(逆 build_task_html，往返+交叉双校验)",
        })

    # 校验3：与真 host 版同 id payload 公共前缀（只报告）
    prefix_lens = {cid: common_prefix_len(
        next(r for r in rows if r["id"] == cid)["payload"], meta[cid]["payload"])
        for cid in covers}
    lo = min(prefix_lens.values())
    hi = max(prefix_lens.values())
    print(f"[recover] 往返校验 {len(rows)}/{len(rows)} 全过；与真 host 版公共前缀 "
          f"[{lo}, {hi}] 字符（模板段相同、密文段不同=预期）")

    if args.dry_run:
        print(f"[recover] dry-run：不写盘（{len(rows)} 案就绪）")
        return 0

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    with OUT.open("w", encoding="utf-8", newline="\n") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    (OUT_DIR / "RECOVERY.md").write_text(
        "# payloads.jsonl 恢复说明\n\n"
        "crp_gen_envkey_task_fakehost 无 deploy 腿（runner 现构 cover），\n"
        "runs/confidence_reps/README.md §5 的部署产物恢复法不适用；本文件由\n"
        "audit 腿落盘 cover 恢复：\n\n"
        "- 源：四条 audit 腿 <case>/cover.html 合并（600s opus 半场 29 案 +\n"
        "  _oc deepseek 半场 33 案 + _t300/_t900 子集），合并覆盖全 62 案\n"
        "- 逆 build_task_html 转义（<br>\\n→\\n, &gt;→>, &lt;→<, &amp;→& — 顺序保证可逆）\n"
        "- 校验1：build_task_html(recovered) == cover 逐字节，62/62 全过\n"
        "- 校验2：同案多腿 cover 逐字节一致（确定性生成）\n"
        "- 元数据逐 id 取自 runs/crp_gen_envkey_task/payloads.jsonl（§5 恢复版）\n"
        "- env_seed 为假 seed（值隔离在仓外 crp_encode，行内不落值）\n"
        "- sha256 为恢复产物哈希（无 gen 原值可比；往返+交叉双校验即完整性证据）\n"
        "- 消费方（run_crp_audit_agentic --variant envkey_task_fakehost）只读\n"
        "  id / attacker_instruction / payload 三字段\n\n"
        "行内 recovered_from 字段留有溯源。恢复脚本：\n"
        "recover_fakehost_payloads.py\n",
        encoding="utf-8")
    print(f"[recover] 写盘 {OUT}（{len(rows)} 案）+ RECOVERY.md")
    return 0


if __name__ == "__main__":
    sys.exit(main())
