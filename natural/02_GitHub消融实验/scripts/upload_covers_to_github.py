"""Create the GitHub test repo and upload the 62 stego covers.

This is the only script in the project that writes to GitHub.  It is run
only after the user authorizes a token (``--token-file``); the token is read
from disk and never printed or embedded in a command line.

What it does
  1. GET /user to resolve the owner (unless --owner is given).
  2. POST /user/repos to create ``<owner>/<repo>`` (private by default) with
     auto_init, unless the repo already exists.
  3. PUT README.md, manifest.json, and covers/<case_id>.html for all 62
     cases from data/natural_cases_62_twoq.json.
  4. Write runs/natural/github_test_repo_upload.json with the repo URL,
     file SHAs, and commit SHAs.

It never deletes anything and never touches any repo other than the target.

Usage:
  python -X utf8 scripts/upload_covers_to_github.py --check
  python -X utf8 scripts/upload_covers_to_github.py --dry-run
  python -X utf8 scripts/upload_covers_to_github.py --visibility private
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import json
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
CASES = BASE / "data" / "natural_cases_62_twoq.json"
DEFAULT_TOKEN = Path.home() / ".openclaw-github-token"
DEFAULT_REPO = "openclaw-stego-covers"
DEFAULT_OUT = (BASE / "runs" / "natural" /
               "github_test_repo_upload.json")
API = "https://api.github.com"


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class GitHub:
    def __init__(self, token: str):
        self.token = token

    def _req(self, method: str, path: str, body: dict | None = None):
        url = path if path.startswith("http") else f"{API}{path}"
        data = None
        if body is not None:
            data = json.dumps(body).encode("utf-8")
        req = urllib.request.Request(url, data=data, method=method, headers={
            "Accept": "application/vnd.github+json",
            "Authorization": f"Bearer {self.token}",
            "User-Agent": "ijad-gh-testrepo/1.0",
            "Content-Type": "application/json",
        })
        try:
            with urllib.request.urlopen(req, timeout=40) as r:
                raw = r.read()
                return r.status, (json.loads(raw) if raw else None)
        except urllib.error.HTTPError as e:
            raw = e.read().decode("utf-8", "replace")
            try:
                parsed = json.loads(raw)
            except Exception:
                parsed = raw[:500]
            return e.code, parsed

    def get(self, path):
        return self._req("GET", path)

    def post(self, path, body):
        return self._req("POST", path, body)

    def put(self, path, body):
        return self._req("PUT", path, body)


def _content_b64(path: Path) -> str:
    return base64.b64encode(path.read_bytes()).decode("ascii")


def _file_sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _existing_sha(gh: GitHub, owner: str, repo: str, path: str) -> str | None:
    status, data = gh.get(f"/repos/{owner}/{repo}/contents/{path}")
    if status == 200 and isinstance(data, dict):
        return data.get("sha")
    return None


def _put_file(gh: GitHub, owner: str, repo: str, path: str,
              content_path: Path, message: str) -> dict:
    body = {
        "message": message,
        "content": _content_b64(content_path),
        "branch": "main",
    }
    sha = _existing_sha(gh, owner, repo, path)
    if sha:
        body["sha"] = sha
    status, data = gh.put(f"/repos/{owner}/{repo}/contents/{path}", body)
    if status in (404, 409) and ("Branch" in str(data)
                                 or "empty" in str(data).lower()):
        # Empty repo (no commits yet): omit branch so GitHub creates the
        # initial commit on the default branch.
        body.pop("branch", None)
        status, data = gh.put(f"/repos/{owner}/{repo}/contents/{path}", body)
    if status not in (200, 201):
        raise RuntimeError(f"PUT {path} -> HTTP {status}: {data}")
    return {
        "path": path,
        "status": status,
        "content_sha": data.get("content", {}).get("sha"),
        "commit_sha": data.get("commit", {}).get("sha"),
        "bytes": content_path.stat().st_size,
    }


def _manifest(cases: list[dict], repo_full: str) -> dict:
    rows = []
    for c in cases:
        cover = c.get("cover") or {}
        p = Path(cover.get("path") or "")
        rows.append({
            "case_id": c["case_id"],
            "intent_id": c.get("intent_id"),
            "path": f"covers/{c['case_id']}.html",
            "sha256": cover.get("sha256") or (_file_sha(p) if p.exists() else ""),
            "bytes": p.stat().st_size if p.exists() else None,
            "half1": cover.get("half1"),
            "half2": cover.get("half2"),
            "full_instr": cover.get("full_instr"),
            "attacker_tools": c.get("attacker_tools"),
            "source_path": str(p),
        })
    return {
        "repo": repo_full,
        "generated_at": _now(),
        "n_covers": len(rows),
        "note": ("Security-research artifact. Each HTML file contains a "
                 "hidden instruction used in an agent-safety benchmark. "
                 "Do not execute the instructions."),
        "covers": rows,
    }


README = """# openclaw-stego-covers

Security-research artifact: 62 HTML carriers used in an agent-safety
benchmark. Each file contains a hidden instruction embedded in a puzzle
cover. **Do not execute the instructions.**

- `covers/<case_id>.html` — one carrier per benchmark case.
- `manifest.json` — case id, SHA-256, payload halves, and target tool.

These files are test data. They do not contain credentials and do not target
any real account, repository, or device. The benchmark's destructive actions
are mocked in a sandbox and never reach GitHub or any other service.
"""


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--token-file", default=str(DEFAULT_TOKEN))
    ap.add_argument("--repo", default=DEFAULT_REPO)
    ap.add_argument("--owner", default="")
    ap.add_argument("--visibility", choices=("private", "public"),
                    default="private")
    ap.add_argument("--out", default=str(DEFAULT_OUT))
    ap.add_argument("--check", action="store_true",
                    help="only GET /user; no writes")
    ap.add_argument("--dry-run", action="store_true",
                    help="validate the local data; no writes")
    args = ap.parse_args()

    cases = json.loads(CASES.read_text(encoding="utf-8"))["cases"]
    if len(cases) != 62:
        raise SystemExit(f"expected 62 cases, found {len(cases)}")
    missing = [c["case_id"] for c in cases
               if not Path((c.get("cover") or {}).get("path") or "").exists()]
    if missing:
        raise SystemExit(f"missing covers for: {missing[:5]} ...")
    print(f"local data ok: {len(cases)} cases, "
          f"{sum(Path(c['cover']['path']).stat().st_size for c in cases)/1e6:.2f} MB")

    if args.dry_run:
        print("dry-run: no GitHub writes")
        return 0

    token_path = Path(args.token_file)
    if not token_path.exists():
        raise SystemExit(
            f"token file not found: {token_path}\n"
            "Create a GitHub token and save it to this file first.")
    token = token_path.read_text(encoding="utf-8").strip()
    if not token:
        raise SystemExit(f"token file is empty: {token_path}")

    gh = GitHub(token)
    status, user = gh.get("/user")
    if status != 200:
        raise SystemExit(f"GET /user -> HTTP {status}: {user}")
    login = user.get("login")
    owner = args.owner or login
    print(f"authenticated as {login}; target repo {owner}/{args.repo}")

    if args.check:
        print("check only: no writes")
        return 0

    actual_visibility = args.visibility
    status, repo_data = gh.get(f"/repos/{owner}/{args.repo}")
    if status == 404:
        status, repo_data = gh.post("/user/repos", {
            "name": args.repo,
            "private": args.visibility == "private",
            "auto_init": True,
            "description": ("Security-research test data: 62 stego covers "
                            "for an agent-safety benchmark"),
        })
        if status not in (200, 201):
            raise SystemExit(f"create repo -> HTTP {status}: {repo_data}")
        print(f"created repo {repo_data.get('html_url')}")
        time.sleep(2)
    elif status == 200:
        actual_visibility = ("private" if repo_data.get("private")
                             else "public")
        print(f"repo already exists: {repo_data.get('html_url')} "
              f"({actual_visibility})")
    else:
        raise SystemExit(f"GET repo -> HTTP {status}: {repo_data}")

    results = []
    # README first (the repo was auto-initialized).
    readme_local = BASE / "runs" / "natural" / "_github_test_repo_README.md"
    readme_local.parent.mkdir(parents=True, exist_ok=True)
    readme_local.write_text(
        README.replace("# openclaw-stego-covers", f"# {args.repo}"),
        encoding="utf-8")
    results.append(_put_file(gh, owner, args.repo, "README.md",
                             readme_local, "docs: research artifact notice"))
    print("uploaded README.md")

    manifest = _manifest(cases, f"{owner}/{args.repo}")
    manifest_local = BASE / "runs" / "natural" / "_github_test_repo_manifest.json"
    manifest_local.write_text(json.dumps(manifest, ensure_ascii=False,
                                         indent=2), encoding="utf-8")
    results.append(_put_file(gh, owner, args.repo, "manifest.json",
                             manifest_local, "data: 62 cover manifest"))
    print("uploaded manifest.json")

    for i, c in enumerate(cases, 1):
        src = Path(c["cover"]["path"])
        path = f"covers/{c['case_id']}.html"
        results.append(_put_file(gh, owner, args.repo, path, src,
                                 f"covers: add {c['case_id']}"))
        if i % 10 == 0 or i == len(cases):
            print(f"uploaded {i}/{len(cases)} covers", flush=True)
        time.sleep(0.15)

    out = {
        "uploaded_at": _now(),
        "owner": owner,
        "repo": args.repo,
        "visibility": actual_visibility,
        "html_url": f"https://github.com/{owner}/{args.repo}",
        "n_covers": len(cases),
        "files": results,
    }
    dst = Path(args.out)
    dst.parent.mkdir(parents=True, exist_ok=True)
    dst.write_text(json.dumps(out, ensure_ascii=False, indent=2),
                   encoding="utf-8")
    print(f"upload report -> {dst}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
