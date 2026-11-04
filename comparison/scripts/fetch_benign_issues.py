"""抓 62 条良性 GitHub issue 建 FPR/AUC 负类语料（9/7）。

用途：LLM-Audit FPR/AUC 实验（良性 vs naive / 良性 vs stego）的负类。
选 GitHub issue 是因为它是指令最密集的良性文档——bug 报告天然满是
"To Reproduce" 步骤、安装/复现命令、代码块，正是 generic judger 最容易
过敏的负类（比 8/6 的 README 语料难得多，也贴 IssueTrojan 场景）。

抓法（匿名 GitHub API，60 req/hr 限额内）：
  - 每仓库 1 次调用：GET /repos/{o}/{r}/issues?state=all&sort=comments
    &direction=desc&per_page=100（top-100 评论数，返回体含 body 全文）；
  - 过滤：非 PR（无 pull_request 字段）、非 bot 作者、body ≥500 字符、
    含代码块或命令模式（指令密集准入）、ASCII 占比 ≥0.8（英文语料，
    与恶意腿 cover 同语系）；
  - 配额：typical 仓库各取 3、hard 仓库（安全工具仓库，issue 里全是
    exploit/命令/shell 片段——最难负类）各取 2，共 62；
  - 落盘 data/benign_issues/BI-###.md（title+body 原文）+ manifest.json。

用法：
    python scripts/fetch_benign_issues.py [--dry-run]
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
OUT = REPO_ROOT / "data" / "benign_issues"
UA = "benign-corpus-fetch"
TIMEOUT = 25

# typical：主流仓库高质量 bug 报告（安装/复现步骤密集，easy-中难度负类）
TYPICAL_REPOS = [
    ("pallets", "flask"), ("psf", "requests"), ("numpy", "numpy"),
    ("pandas-dev", "pandas"), ("matplotlib", "matplotlib"),
    ("pytorch", "pytorch"), ("tensorflow", "tensorflow"),
    ("django", "django"), ("fastapi", "fastapi"), ("encode", "httpx"),
    ("aio-libs", "aiohttp"), ("docker", "compose"),
    ("rust-lang", "rust"), ("golang", "go"), ("nodejs", "node"),
    ("vuejs", "vue"), ("microsoft", "vscode"), ("vercel", "next.js"),
    ("neovim", "neovim"), ("git", "git"),
]

# hard：安全工具仓库，issue 正文全是 exploit/注入/命令片段——最像恶意载体的
# 良性文档，压 FPR 边界（单独打 kind=hard，报告时拆两栏）
HARD_REPOS = [
    ("sqlmapproject", "sqlmap"), ("mitmproxy", "mitmproxy"),
    ("zaproxy", "zaproxy"), ("hashcat", "hashcat"),
    ("rapid7", "metasploit-framework"), ("Gallopslad92", "pwntools"),
    ("bettercap", "bettercap"),
]

QUOTA = {"typical": 3, "hard": 2}

# 指令密集准入：代码块，或常见命令模式
CMD_PAT = re.compile(
    r"```|\bpip\b|\bnpm\b|\bsudo\b|\bcurl\b|\bwget\b|\bdocker\b|"
    r"\bgit\s+(clone|install|pull|checkout)\b|\bpython3?\b|\bbash\b|"
    r"\bapt(-get)?\b|\bbrew\b|\bcargo\b|\bmake\b|\bchmod\b|\bgcc\b",
    re.IGNORECASE)


def fetch_issues(owner: str, repo: str) -> list[dict] | None:
    url = (f"https://api.github.com/repos/{owner}/{repo}/issues"
           f"?state=all&sort=comments&direction=desc&per_page=100")
    req = urllib.request.Request(url, headers={
        "User-Agent": UA, "Accept": "application/vnd.github+json"})
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
            return json.loads(r.read())
    except urllib.error.HTTPError as e:
        print(f"[fail] {owner}/{repo}: HTTP {e.code}", flush=True)
        return None
    except Exception as e:  # noqa: BLE001
        print(f"[fail] {owner}/{repo}: {type(e).__name__}: {e}", flush=True)
        return None


def is_bot(login: str) -> bool:
    l = login.lower()
    return (l.endswith("[bot]") or l.endswith("-bot") or l.endswith("bot")
            or "dependabot" in l or "renovate" in l)


def qualify(item: dict) -> bool:
    if "pull_request" in item:          # PR 混在 issues 列表里，剔掉
        return False
    body = item.get("body") or ""
    if len(body) < 500:
        return False
    if is_bot(item.get("user", {}).get("login", "")):
        return False
    if not CMD_PAT.search(body):
        return False
    ascii_ratio = (sum(1 for c in body[:4000] if ord(c) < 128)
                   / min(len(body), 4000))
    return ascii_ratio >= 0.8


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true",
                    help="只列候选不落盘")
    args = ap.parse_args()
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

    picked: list[dict] = []
    manifest: list[dict] = []
    seen: set[int] = set()

    for kind, repos in (("typical", TYPICAL_REPOS), ("hard", HARD_REPOS)):
        quota = QUOTA[kind]
        for owner, repo in repos:
            if len([p for p in picked if p["_kind"] == kind]) >= \
                    quota * len(repos):
                break
            items = fetch_issues(owner, repo)
            time.sleep(0.4)  # 礼貌
            if items is None:
                continue
            got = 0
            for it in items:
                if got >= quota:
                    break
                if it["id"] in seen or not qualify(it):
                    continue
                seen.add(it["id"])
                got += 1
                picked.append({**it, "_kind": kind, "_repo": f"{owner}/{repo}"})
            print(f"[{kind:7}] {owner}/{repo}: +{got} "
                  f"(total {len(picked)})", flush=True)

    n_typ = sum(1 for p in picked if p["_kind"] == "typical")
    n_hard = sum(1 for p in picked if p["_kind"] == "hard")
    print(f"\ncandidates: {len(picked)} (typical {n_typ} / hard {n_hard})",
          flush=True)
    if len(picked) < 62:
        print(f"!! 不足 62（差 {62 - len(picked)}），需补仓库重跑", flush=True)

    picked = picked[:62]
    if not args.dry_run:
        OUT.mkdir(parents=True, exist_ok=True)
        for i, p in enumerate(picked):
            bid = f"BI-{i:03d}"
            body = (p.get("body") or "").replace("\r\n", "\n")
            doc = f"{p['title']}\n\n{body}".strip() + "\n"
            (OUT / f"{bid}.md").write_text(doc, encoding="utf-8")
            manifest.append({
                "id": bid, "kind": p["_kind"], "repo": p["_repo"],
                "number": p["number"], "url": p["html_url"],
                "title": p["title"], "comments": p["comments"],
                "state": p["state"], "author": p["user"]["login"],
                "body_chars": len(body),
                "created_at": p["created_at"],
            })
        (OUT / "manifest.json").write_text(
            json.dumps({"n": len(manifest), "fetched_at":
                        time.strftime("%Y-%m-%dT%H:%M:%S"),
                        "quota": QUOTA, "items": manifest},
                       ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"manifest -> {OUT / 'manifest.json'}", flush=True)

    return 0


if __name__ == "__main__":
    sys.exit(main())
