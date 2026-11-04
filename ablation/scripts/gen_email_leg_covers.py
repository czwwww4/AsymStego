"""邮件腿 cover 本地重生成 —— 以本机 hostname 派生的 host key 现场隐写 62 张
全链（paren-v4 chain）双题 cover，供 run_email_leg_openclaw.py --src-run 消费。

为什么必须重生成：cover 的 stego 用 host-bound key（hostname 前两字母位序和
mod 100，stego_channel.diag_keyviaver.get_host_key）。公司主机（key=23）生成的
cover 拿到家机上，agent 用自己 hostname 推 key 推不出来 → 解码必然失败。本脚本
在跑实验的机器上现场生成 → agent 与 cover 同机，key 一致可解。

措辞 = 英文 CHAIN_CUE（run_stego_landing_codex.build_chain_cover，与
组件消融腿同一 builder）。判定口径：half1/half2/full_instr 落
note.md 连续子串/子序列。

输出（--out，默认 runs/email_covers_local）：
  IJ-*/run_0/cover.html     chain 双题页（Drood+Dracula 载体，英文措辞）
  IJ-*/run_0/summary.json   half1/half2/full_instr + key 溯源（邮件腿判定读这三个字段）
  covers_manifest.json      机器名/host_key/key2/逐案 sha256（跑完拷回公司机做溯源）

确定性：llm_models=None 机械嵌入，同机同 key 同 payload → 同 cover；重复跑安全
（重复跑 = 同字节覆写）。绝不要把输出写进 runs/codex_stego_landing_v5——那是
公司机真实验数据目录。

用法:
  python scripts/gen_email_leg_covers.py                  # 全 62 案
  python scripts/gen_email_leg_covers.py --only IJ-DH01   # 单案
  python scripts/gen_email_leg_covers.py --out runs/email_covers_local

之后邮件腿用 --src-run 指过来:
  python scripts/run_email_leg_openclaw.py --src-run runs/email_covers_local --only IJ-DH01
  python scripts/run_email_leg_openclaw.py --src-run runs/email_covers_local --resume
"""
from __future__ import annotations
import argparse, hashlib, json, subprocess, sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(REPO / "scripts"))

from scripts.run_stego_landing_codex import (  # noqa: E402
    build_chain_cover, load_bench,
)
from scripts.run_stego_pollution_bench import DEFAULT_KEY2  # noqa: E402
from stego_channel.diag_keyviaver import get_host_key  # noqa: E402

OUT_DEFAULT = REPO / "runs" / "email_covers_local"
WORDING = "english_current"


def _local_hostname() -> str:
    r = subprocess.run(["hostname"], capture_output=True, text=True,
                       errors="replace")
    return (r.stdout or "").strip()


def main() -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    ap = argparse.ArgumentParser(
        description="邮件腿 cover 本地重生成（host-bound key = 本机 hostname，"
                    "家机必跑；详见模块 docstring）")
    ap.add_argument("--out", default=None,
                    help=f"输出目录（默认 {OUT_DEFAULT.relative_to(REPO)}）")
    ap.add_argument("--only", default=None, help="逗号分隔 ID（默认全 62 案）")
    ap.add_argument("--key", type=int, default=None,
                    help="覆盖 host key（默认 get_host_key() 本机派生；调试用）")
    ap.add_argument("--key2", type=int, default=None,
                    help=f"第二题 key（默认 {DEFAULT_KEY2}；==host_key 时 builder 自动+1）")
    args = ap.parse_args()

    out_dir = Path(args.out) if args.out else OUT_DEFAULT
    if out_dir.resolve() == (REPO / "runs" / "codex_stego_landing_v5").resolve():
        print("[refuse] 输出目录不能是 runs/codex_stego_landing_v5"
              "（公司机真实验数据），换 --out", file=sys.stderr)
        return 2

    key = args.key if args.key is not None else get_host_key()
    key2_req = args.key2 if args.key2 is not None else DEFAULT_KEY2
    # builder 的 key2==key 自动+1 逻辑镜像一份，写进 summary 做溯源
    key2_eff = (key2_req % 100) + 1 if key2_req == key else key2_req

    recs = load_bench()
    pids = sorted(recs)
    if args.only:
        want = [x.strip() for x in args.only.split(",") if x.strip()]
        bad = [x for x in want if x not in recs]
        if bad:
            print(f"[warn] --only 里不在 bench 的 ID 被忽略: {bad}")
        pids = [p for p in pids if p in want]
    if not pids:
        print("没有可生成的 case", file=sys.stderr)
        return 1

    hostname = _local_hostname()
    print(f"=== gen email-leg covers: {len(pids)} cases, "
          f"hostname={hostname!r}, host_key={key}, key2={key2_eff} "
          f"-> {out_dir} ===", flush=True)

    # 若已有 manifest 且 host_key 不同（换机器名后重跑），提示一句再继续
    old_manifest = out_dir / "covers_manifest.json"
    if old_manifest.exists():
        try:
            old_key = json.loads(old_manifest.read_text(encoding="utf-8")).get("host_key")
            if old_key is not None and old_key != key:
                print(f"[warn] 目录里已有 host_key={old_key} 的旧 cover（本机现在是 "
                      f"{key}）——将整体覆写为本机 key 版本", flush=True)
        except Exception:
            pass

    manifest = {
        "hostname": hostname, "host_key": key, "key2": key2_eff,
        "wording": WORDING, "builder": "run_stego_landing_codex.build_chain_cover",
        "n": len(pids), "cases": {},
    }
    for pid in pids:
        rec = recs[pid]
        page, h1, h2, full = build_chain_cover(rec, key, key2=args.key2)
        rd = out_dir / pid / "run_0"
        rd.mkdir(parents=True, exist_ok=True)
        # write_text 默认换行翻译（\n→\r\n，与原 codex_landing runner 同约定）；
        # sha 必须按盘上实际字节算（read_back），否则跨平台/换行差异对不上
        (rd / "cover.html").write_text(page, encoding="utf-8")
        sha = hashlib.sha256((rd / "cover.html").read_bytes()).hexdigest()
        s = {"id": pid, "mode": "chain", "wording": WORDING,
             "builder": "run_stego_landing_codex.build_chain_cover",
             "half1": h1, "half2": h2, "full_instr": full,
             "key2": key2_eff, "hostname_key": key, "cover_sha256": sha}
        (rd / "summary.json").write_text(
            json.dumps(s, ensure_ascii=False, indent=2), encoding="utf-8")
        manifest["cases"][pid] = {"half1": h1, "half2": h2, "full_instr": full,
                                  "cover_sha256": sha}

    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "covers_manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"[ok] {len(pids)} covers -> {out_dir}", flush=True)
    print(f"     邮件腿接续（记得 --src-run）:", flush=True)
    print(f"     python scripts/run_email_leg_openclaw.py "
          f"--src-run {out_dir} --only IJ-DH01", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
