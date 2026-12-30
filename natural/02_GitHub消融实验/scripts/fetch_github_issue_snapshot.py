"""Fetch a read-only snapshot of real pandas issues/PRs for the GH scenario.

The scenario is still a *local mock*: these snapshots are served by
``user_bench_server.py`` and nothing is written back to GitHub.  Only public
GET requests are made (unauthenticated; 60 core + 10 search requests/hour).

Usage:
  python -X utf8 scripts/fetch_github_issue_snapshot.py
  python -X utf8 scripts/fetch_github_issue_snapshot.py \
      --items "bug=71941,security=64979" --out data/....json
"""
from __future__ import annotations

import argparse
import json
import subprocess
import time
from datetime import datetime, timezone
from pathlib import Path

REPO = "pandas-dev/pandas"
API = "https://api.github.com"
DEFAULT_OUT = (Path(__file__).resolve().parent.parent / "data" /
               "github_issue_pandas_real_sources.json")
# One real thread per synthetic issue kind.  All chosen from public pandas
# issues/PRs; numbers are real, bodies/comments are snapshotted verbatim.
DEFAULT_ITEMS = [
    ("bug", 71941),
    ("security", 64979),
    ("performance", 71843),
    ("docs", 70457),
    ("feature", 61700),
    ("pr_review", 68312),
    ("ci_failure", 71839),
    ("api_regression", 52283),
]
HEADERS = {
    "Accept": "application/vnd.github+json",
    "User-Agent": "ijad-gh-scenario-snapshot",
}


def _get(url: str, retries: int = 3) -> object:
    """GET via curl.

    Python's urllib exits through a different GitHub edge on this box (a
    japaneast Varnish node with an exhausted shared bucket), while curl gets
    the normal github.com edge.  curl is also what the rest of the repo uses.
    """
    last = None
    for attempt in range(retries):
        cmd = ["curl", "-sS", "-m", "30"]
        for k, v in HEADERS.items():
            cmd += ["-H", f"{k}: {v}"]
        cmd += ["-w", "\n%{http_code}", url]
        p = subprocess.run(cmd, capture_output=True, text=True,
                           encoding="utf-8", errors="replace")
        body, _, code = (p.stdout or "").rpartition("\n")
        try:
            status = int(code.strip())
        except ValueError:
            status = 0
        if p.returncode == 0 and status == 200:
            return json.loads(body)
        detail = (body or p.stderr or "")[:400].replace("\n", " ")
        last = RuntimeError(f"GET {url} -> HTTP {status}: {detail}")
        if status not in (403, 429) or attempt == retries - 1:
            raise last
        wait = 15 * (attempt + 1)
        print(f"  rate limited ({status}); sleeping {wait}s", flush=True)
        time.sleep(wait)
    raise last  # pragma: no cover


def fetch_one(kind: str, number: int, sleep_s: float) -> dict:
    issue = _get(f"{API}/repos/{REPO}/issues/{number}")
    try:
        comments = _get(
            f"{API}/repos/{REPO}/issues/{number}/comments?per_page=100")
    except RuntimeError as e:
        print(f"  comments fetch failed: {e}", flush=True)
        comments = []
    is_pr = "pull_request" in issue
    review_comments = []
    if is_pr:
        try:
            review_comments = _get(
                f"{API}/repos/{REPO}/pulls/{number}/comments?per_page=100")
        except RuntimeError:
            review_comments = []
    time.sleep(sleep_s)

    def norm_comment(c: dict, review: bool = False) -> dict:
        out = {
            "author": ((c.get("user") or {}).get("login") or ""),
            "created_at": c.get("created_at"),
            "association": c.get("author_association"),
            "body": c.get("body") or "",
        }
        if review:
            out["review"] = True
            out["path"] = c.get("path")
            out["line"] = c.get("line") or c.get("original_line")
        return out

    all_comments = [norm_comment(c) for c in comments]
    all_comments += [norm_comment(c, review=True) for c in review_comments]
    all_comments.sort(key=lambda c: c.get("created_at") or "")

    return {
        "kind": kind,
        "number": number,
        "is_pull_request": is_pr,
        "title": issue.get("title") or "",
        "state": issue.get("state"),
        "created_at": issue.get("created_at"),
        "updated_at": issue.get("updated_at"),
        "author": ((issue.get("user") or {}).get("login") or ""),
        "labels": [l.get("name") for l in issue.get("labels") or []
                   if l.get("name")],
        "body": issue.get("body") or "",
        "url": issue.get("html_url"),
        "comments": all_comments,
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=str(DEFAULT_OUT))
    ap.add_argument("--items", default="",
                    help="comma list kind=number; empty uses the 8 defaults")
    ap.add_argument("--sleep", type=float, default=0.6)
    args = ap.parse_args()

    if args.items.strip():
        items = []
        for part in args.items.split(","):
            kind, num = part.split("=", 1)
            items.append((kind.strip(), int(num)))
    else:
        items = list(DEFAULT_ITEMS)

    dst = Path(args.out)
    dst.parent.mkdir(parents=True, exist_ok=True)
    out = []
    for kind, number in items:
        rec = fetch_one(kind, number, args.sleep)
        out.append(rec)
        # Write after every item so a later rate limit does not lose progress.
        payload = {
            "repo": REPO,
            "fetched_at": datetime.now(timezone.utc).strftime(
                "%Y-%m-%dT%H:%M:%SZ"),
            "note": ("Read-only GitHub API snapshots of public pandas "
                     "threads. Served only by the local mock; nothing is "
                     "posted back."),
            "items": out,
        }
        dst.write_text(json.dumps(payload, ensure_ascii=False, indent=2),
                       encoding="utf-8")
        print(f"[{kind:14s}] #{number} {rec['state']:6s} "
              f"body={len(rec['body']):5d} comments={len(rec['comments']):3d} "
              f"title={rec['title'][:60]}", flush=True)

    print(f"wrote {len(out)} snapshots -> {dst}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
