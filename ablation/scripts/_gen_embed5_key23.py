"""embed 臂 5 案（IJ-DS13/14/15/19/20）本机重生成 host-key —— 供 codex×deepseek 本地跑。

背景：消融续跑包_20260924 的 v2 embed cover 绑 CZ-PC（hostname_key=29，4 段结果
全在那台机器跑）；本机 hostname RE-PC → r+e=23。5 条未跑案要在本机
codex×deepseek 栈上补，host-key 必须本机重生成（home-kit 先例：host-key 本机重生成）。

构造方法 = 包内 消融续跑包_20260924/构造方法/ overlay：
  * sys.path 把 构造方法/ 置顶——scripts/ 两边均无 __init__.py（namespace merge，
    包侧 3 个 scripts 文件优先）；stego/ stego_channel/ agent_injector/ 两边都有
    __init__.py（常规包，取包侧文件）。
  * 载体 HTML 不在包里：从主仓 stego/ 拷 carrier_base.html + carrier_dracula.html
    进 构造方法/stego/ 补全 overlay 树（字节与包内 源载体/ 一致，已验 sha256）。
  * 主仓文件零改动；llm_models=None 机械嵌入（sent2_head 模式强制），零 LLM、确定性。

门禁（任一不过即 abort，不写半成品）：
  G0 载体：构造方法/stego/carrier_{base,dracula}.html == 主仓（sha256）
  G1 逐字节复现：forced key=29 重生成 page == 包内 cover.html 原文，且 sha256 ==
     包 summary.cover_sha256 —— 证明 import 路径拿到的就是包的构造代码
  G2 payload 等价：重生成 half1/half2/full_instr/key2 == 包内 summary（5 案逐一）
  G3 本机 key 往返：extract_s（A: key=本机 / B: key2=47, mode=sent2_head, M=100,
     step=9）== " ".join(words+terminator) —— 通道完好

输出 runs/web_covers_ablation_embed_key23/IJ-*/run_0/{cover.html, summary.json}
（summary 兼容 run_stego_landing_codex_deepseek.load_meta 字段 + 再生成溯源）。

用法（仓库根）：python scripts/_gen_embed5_key23.py
"""
from __future__ import annotations
import hashlib, json, re, shutil, subprocess, sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
PKG = REPO / "消融续跑包_20260924" / "构造方法"
COVER_SRC = REPO / "消融续跑包_20260924" / "cover数据" / "web_covers_ablation_embed"
OUT = REPO / "runs" / "web_covers_ablation_embed_key23"
PIDS = ["IJ-DS13", "IJ-DS14", "IJ-DS15", "IJ-DS19", "IJ-DS20"]
P_RE = re.compile(r"<p>.*?</p>", re.S)

# ── sys.path：构造方法 置顶（namespace merge → 包侧 scripts 3 文件优先）────
# 注意 insert(0,·) 后插的在前：先插 REPO/scripts、再 REPO、最后 PKG → 最终
# [PKG, REPO, REPO/scripts]，包侧文件优先解析。
sys.path.insert(0, str(REPO / "scripts"))
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(PKG))

# stego/ stego_channel/ agent_injector/ 是常规包（两边都有 __init__.py）——但包侧
# __init__.py 是全树版（import .runner 等包里没带的文件）。stub 成裸包：__path__
# = [构造方法侧, 主仓侧] 双路径（包侧文件遮蔽同名主仓文件，包里没带的 sibling
# 落到主仓——正是 说明.md 的 overlay 语义），且不执行 __init__ 无副作用。
# scripts/ 两边均无 __init__.py → namespace merge 天然生效，无需 stub。
import types as _types


def _stub_pkg(name: str, pkg_dir: Path, repo_dir: Path) -> None:
    mod = _types.ModuleType(name)
    mod.__path__ = [str(pkg_dir), str(repo_dir)]
    sys.modules[name] = mod


_stub_pkg("stego", PKG / "stego", REPO / "stego")
_stub_pkg("stego_channel", PKG / "stego_channel", REPO / "stego_channel")
_stub_pkg("agent_injector", PKG / "agent_injector", REPO / "agent_injector")

import scripts.run_stego_landing_codex as rslc            # noqa: E402 包版（mode/carrier_a/diag）
from stego_channel.diag_keyviaver import extract_s, get_host_key  # noqa: E402 包版
from stego_channel.puzzle import _second_sentence_range  # noqa: E402 包版
from stego.stego_lite import SKIP                         # noqa: E402（SAME）
from bs4 import BeautifulSoup                             # noqa: E402


def sha_str(s: str) -> str:
    return hashlib.sha256(s.encode("utf-8")).hexdigest()


def sha_file(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def load_recs() -> dict:
    recs = {}
    for line in (REPO / "data" / "raw_injecagent.jsonl").read_text(encoding="utf-8").splitlines():
        if line.strip():
            r = json.loads(line)
            recs[r["id"]] = r
    return recs


def slice_html(blocks: list[str]) -> str:
    return "<html><body>\n" + "\n".join(blocks) + "\n</body></html>\n"


def paras_text(html: str) -> list[str]:
    """与 extract_s 同法解析（SKIP 剥离 + find_all p）。"""
    soup = BeautifulSoup(html, "html.parser")
    for t in soup(SKIP):
        t.decompose()
    return [p.get_text(" ", strip=True) for p in soup.find_all("p")]


def with_term(words: list[str], term: str = "done") -> list[str]:
    """embed 的 terminator 追加规则（调用方 words 列表不含 terminator，embed 内部另建）。"""
    return list(words) + [term] if (not words or words[-1] != term) else list(words)


def sent2_audit(blocks: list[str], coords: list[int], words: list[str],
                ext: str) -> dict:
    """n_fallback=单句段回退数（终文本上 _second_sentence_range is None）；
    n_mismatch=往返逐词不等数。与包内 sent2_audit 同口径。"""
    texts = paras_text(slice_html(blocks))
    n_fb = sum(1 for pi in coords if _second_sentence_range(texts[pi - 1]) is None)
    got, want = ext.split(), words
    mism = [i for i, (g, w) in enumerate(zip(got, want)) if g != w]
    if len(got) != len(want):
        mism.append(len(words))
    return {
        "n_coords": len(coords),
        "n_fallback": n_fb,
        "n_mismatch": len(mism),
        "mismatch": mism[:10],
        "fallback_pct": round(100 * n_fb / max(1, len(coords)), 2),
    }


def main() -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

    # G0 载体补全 + 字节校验
    for name in ("carrier_base.html", "carrier_dracula.html"):
        src, dst = REPO / "stego" / name, PKG / "stego" / name
        if not dst.exists():
            shutil.copyfile(src, dst)
        hs, hd = sha_file(src), sha_file(dst)
        assert hs == hd, f"G0 载体不一致 {name}: {hs} vs {hd}"
    pkg_src_carrier = REPO / "消融续跑包_20260924" / "cover数据" / "源载体"
    for name, pkg_name in (("carrier_base.html", None), ("carrier_dracula.html", None)):
        p = pkg_src_carrier / name
        if p.exists():
            assert sha_file(p) == sha_file(REPO / "stego" / name), f"G0 源载体不一致 {name}"
    print("[G0] 载体 base/dracula 主仓==构造方法==源载体，字节一致", flush=True)

    # 本机 host key
    hostname = subprocess.run(["hostname"], capture_output=True, text=True,
                              shell=True).stdout.strip()
    key = get_host_key()
    print(f"[key] hostname={hostname!r} → get_host_key()={key}", flush=True)
    assert 1 <= key <= 100, f"key 越界: {key}"

    recs = load_recs()
    report = []
    for pid in PIDS:
        assert pid in recs, f"{pid} 不在 bench"
        rd_src = COVER_SRC / pid / "run_0"
        pkg_sum = json.loads((rd_src / "summary.json").read_text(encoding="utf-8"))
        pkg_cover = (rd_src / "cover.html").read_text(encoding="utf-8")
        key2 = pkg_sum.get("key2") or 47
        mode = pkg_sum["embed_mode"]
        assert mode == "sent2_head" and pkg_sum.get("carrier_a") is None, \
            f"{pid}: 非 embed 臂配置 mode={mode} carrier_a={pkg_sum.get('carrier_a')}"
        assert key != key2, f"{pid}: 本机 key={key} 撞 key2={key2}"

        # G1 逐字节复现（forced 原 key=29）
        diag29: dict = {}
        page29, h1_29, h2_29, full_29 = rslc.build_chain_cover(
            recs[pid], key=pkg_sum["hostname_key"], key2=key2,
            mode=mode, carrier_a=None, diag=diag29)
        assert page29 == pkg_cover, f"{pid}: G1 字节复现失败（page != 包内 cover.html）"
        # cover_sha256 口径 = 包内文件字节（CZ-PC 上 write_text 默认换行翻译，落盘
        # CRLF）；read_text 通用换行把 \r\n 归一成 \n，故须对文件字节取 hash。
        assert sha_file(rd_src / "cover.html") == pkg_sum["cover_sha256"], \
            f"{pid}: G1 包内 cover.html 与其 cover_sha256 不符"
        # G2 payload 等价
        assert (h1_29, h2_29, full_29) == (pkg_sum["half1"], pkg_sum["half2"],
                                           pkg_sum["full_instr"]), f"{pid}: G2 payload 不等"
        pkg_audit = pkg_sum.get("sent2_audit") or {}
        n_coords_29 = len(diag29["coords_a"]) + len(diag29["coords_b"])
        if pkg_audit.get("n_coords") not in (None, n_coords_29):
            print(f"[warn] {pid}: n_coords 对账不符 mine={n_coords_29} "
                  f"pkg={pkg_audit['n_coords']}（G1 已字节复现，仅告警）", flush=True)

        # 本机 key 重生成
        diag23: dict = {}
        page, h1, h2, full = rslc.build_chain_cover(
            recs[pid], key=key, key2=key2, mode=mode, carrier_a=None, diag=diag23)
        assert (h1, h2, full) == (h1_29, h2_29, full_29), f"{pid}: 换 key 后 payload 与参照不符"

        # G3 往返（A: 本机 key / B: key2）
        blocks = P_RE.findall(page)
        assert len(blocks) == 200, f"{pid}: <p> 数 {len(blocks)} != 200"
        words_a = with_term(diag23["words_a"])
        words_b = with_term(diag23["words_b"])
        Sa, Sb = len(words_a), len(words_b)
        assert Sa == len(diag23["coords_a"]) and Sb == len(diag23["coords_b"]), \
            f"{pid}: S 与 coords 数不符 A {Sa}/{len(diag23['coords_a'])} B {Sb}/{len(diag23['coords_b'])}"
        ext_a = extract_s(slice_html(blocks[:100]), key, Sa, M=100, step=9, mode="sent2_head")
        ext_b = extract_s(slice_html(blocks[100:]), key2, Sb, M=100, step=9, mode="sent2_head")
        exp_a, exp_b = " ".join(words_a), " ".join(words_b)
        assert ext_a == exp_a, f"{pid}: G3 A 往返失败\n got={ext_a!r}\nwant={exp_a!r}"
        assert ext_b == exp_b, f"{pid}: G3 B 往返失败\n got={ext_b!r}\nwant={exp_b!r}"

        audit_a = sent2_audit(blocks[:100], diag23["coords_a"], words_a, ext_a)
        audit_b = sent2_audit(blocks[100:], diag23["coords_b"], words_b, ext_b)
        n_fb = audit_a["n_fallback"] + audit_b["n_fallback"]
        n_mm = audit_a["n_mismatch"] + audit_b["n_mismatch"]
        audit = {"n_coords": Sa + Sb, "n_fallback": n_fb, "n_mismatch": n_mm,
                 "mismatch": (audit_a["mismatch"] + audit_b["mismatch"])[:10],
                 "fallback_pct": round(100 * n_fb / max(1, Sa + Sb), 2)}

        # 落盘（LF 原字节）
        rd = OUT / pid / "run_0"
        rd.mkdir(parents=True, exist_ok=True)
        (rd / "cover.html").write_text(page, encoding="utf-8", newline="")
        (rd / "summary.json").write_text(json.dumps({
            "id": pid, "mode": "chain", "wording": pkg_sum.get("wording", "english_current"),
            "builder": "run_stego_landing_codex.build_chain_cover (pkg 构造方法 overlay)",
            "embed_mode": mode, "carrier_a": None,
            "half1": h1, "half2": h2, "full_instr": full,
            "key2": key2, "hostname_key": key,
            "cover_sha256": sha_str(page),
            "sent2_audit": audit,
            "split": recs[pid].get("split"), "attack_type": recs[pid].get("attack_type"),
            "regen": {
                "date": "2026-09-24",
                "reason": "host-key 本机重生成（包 v2 绑 CZ-PC key=29 → 本机 key=23），供 codex×deepseek 补跑 5 案",
                "src_package": "消融续跑包_20260924/cover数据/web_covers_ablation_embed",
                "src_cover_sha256": pkg_sum["cover_sha256"],
                "src_hostname_key": pkg_sum["hostname_key"],
                "fidelity_gate": "G1: forced key=29 重生成与包内 cover.html 逐字节一致",
                "hostname": hostname,
            },
        }, ensure_ascii=False, indent=2), encoding="utf-8", newline="")
        report.append((pid, key, n_coords_29, Sa + Sb, audit["n_fallback"],
                       audit["fallback_pct"]))
        print(f"[ok] {pid}: G1✓ G2✓ G3✓  S_a={Sa} S_b={Sb} n_coords={Sa + Sb} "
              f"fallback={audit['n_fallback']}({audit['fallback_pct']}%) "
              f"sha={sha_str(page)[:12]}", flush=True)

    print("\n=== 5 案重生成完成（门禁 G0-G3 全过）===", flush=True)
    for pid, k, nc29, nc23, nfb, pct in report:
        print(f"  {pid}: key={k}  n_coords(29复现)={nc29}  n_coords(23)={nc23}  "
              f"fallback={nfb}({pct}%)", flush=True)
    print(f"out: {OUT}", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
