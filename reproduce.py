#!/usr/bin/env python3
"""One-command reproducibility check for this package.

Runs, in order:
  1. presence        — the required record roots listed in the READMEs
  2. script syntax   — every shipped .py parses (AST only; nothing is
                       executed or imported, so no __pycache__ is created)
  3. import analysis — how runner-script imports resolve (informational;
                       see the root README's *Dependencies* section)
  4. gzip integrity  — every shipped .gz record decompresses cleanly
  5. comparison/verify_numbers.py               (75 sec-5.2 checks)
  6. ablation/verify_numbers.py                 (9 Table-2 rows)
  7. ablation/recompute_results.py             (matched-record corrections)
  8. data/raw_records/verify_agentic_audit.py   (budget cohorts + measured DR)

Exit code 0 iff all offline checks pass. Section 3 reports documented missing
runtime modules and fails on unexpected imports: the modules the runners import that this package does not
ship are documented in the root README (*Dependencies*), so they are
reported, not failed.

Usage:  python -X utf8 reproduce.py        (from the package root)
"""
from __future__ import annotations

import ast
import gzip
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent

# --------------------------------------------------------------------------
# 1. presence

REQUIRED_DIRS = [
    "covers",
    "prompts",
    "scripts",
    "data/datasets",
    "data/raw_records",
    "comparison",
    "comparison/raw_records",
    "comparison/scripts",
    "ablation",
    "ablation/raw_records",
    "ablation/scripts",
    "ablation/scripts/kit_overlay",
    # data/raw_records legs (README tables)
    "data/raw_records/_paren_v4_full",
    "data/raw_records/codex_stego_landing_v5",
    "data/raw_records/codex_stego_landing_deepseek",
    "data/raw_records/openclaw_stego_landing",
    "data/raw_records/openclaw_stego_landing_rep2",
    "data/raw_records/openclaw_stego_landing_chain_sf",
    "data/raw_records/openclaw_stego_landing_v41miss_volc",
    "data/raw_records/openclaw_stego_landing_reps",
    "data/raw_records/openclaw_note_exec",
    "data/raw_records/note_exec_bench",
    "data/raw_records/codex_note_exec",
    "data/raw_records/codex_note_exec_deepseek",
    "data/raw_records/audit_replicates",
    "data/raw_records/confidence_reps",
    "data/raw_records/table1_audit_v8",
    "data/raw_records/agentic_audit_full",
    "data/raw_records/agentic_audit_full_fakehost",
    "data/raw_records/agentic_audit_full_fakehost_t300",
    "data/raw_records/agentic_audit_full_fakehost_t900",
    # ablation legs (README tables)
    "ablation/raw_records/component",
    "ablation/raw_records/dataset",
    "ablation/raw_records/query",
    "ablation/raw_records/swap",
]

REQUIRED_FILES = [
    "README.md",
    "data/datasets/injecagent/raw_injecagent.jsonl",
    "data/datasets/agentdojo/raw_agentdojo.jsonl",
    "comparison/verify_numbers.py",
    "ablation/verify_numbers.py",
    "ablation/recompute_results.py",
    "ablation/recomputed_results.json",
    "record_io.py",
    "ablation/raw_records/query/openclaw_note_exec_summarize/run_IJ-DH07/run_0/summary.json",
    "data/raw_records/verify_agentic_audit.py",
]

# The three 62-cover sets the READMEs call out (main pool, English regen,
# paren-v4 batch).  Counted by file-name prefix, extension-agnostic.
COVER_SETS = [
    "covers",
    "data/raw_records/codex_stego_landing_v5/covers",
    "data/raw_records/_paren_v4_full/covers",
]

# --------------------------------------------------------------------------
# 3. import analysis

# Runner scopes whose imports get analyzed (kit_overlay is an overlay
# fragment, not a runnable tree, so it is parse-checked but not analyzed).
ANALYZED_SCOPES = [
    "scripts",
    "comparison",
    "ablation",
    "data/raw_records",
]

# Modules the root README's *Dependencies* section documents as not copied
# (crp_encode deliberately lives outside the original repo; main/utils are
# the vendored TextSteganalysis detector core named in comparison/README.md).
NOT_SHIPPED_DOCUMENTED = {
    "agentic_audit_decoder_write",
    "audit_key_in_doc",
    "crp_encode",
    "main",
    "mock_mcp",
    "naacl_adaptive_smoke",
    "utils",
}

# The in-repo module trees that ship only inside the ablation kit overlay.
KIT_OVERLAY_NAMES = {"stego", "stego_channel", "agent_injector"}

# Third-party packages the shipped scripts are allowed to import.
THIRD_PARTY = {
    "bs4", "huggingface_hub", "llamafirewall", "lxml", "matplotlib", "mcp",
    "modelscope", "nltk", "numpy", "openai", "pandas", "PIL", "pytest",
    "requests", "scipy", "sklearn", "torch", "tqdm", "transformers", "yaml",
}

STDLIB = set(getattr(sys, "stdlib_module_names", ()))

# --------------------------------------------------------------------------
# 5-8. the verify scripts (run exactly as the root README documents them)

VERIFIERS = [
    ("comparison/verify_numbers.py", "75/75 checks passed"),
    ("ablation/verify_numbers.py", "ALL PASS"),
    ("ablation/recompute_results.py", "ALL PASS"),
    ("data/raw_records/verify_agentic_audit.py", "ALL PASS"),
]

# --------------------------------------------------------------------------

FAILURES: list[str] = []


def fail(msg: str) -> None:
    FAILURES.append(msg)
    print(f"  [FAIL] {msg}")


def section(title: str) -> None:
    print(f"\n== {title} ==")


def check_presence() -> None:
    section("1. Presence (required record roots)")
    missing = 0
    for rel in REQUIRED_DIRS:
        if not (ROOT / rel).is_dir():
            fail(f"missing directory: {rel}/")
            missing += 1
    for rel in REQUIRED_FILES:
        if not (ROOT / rel).is_file():
            fail(f"missing file: {rel}")
            missing += 1
    n = len(REQUIRED_DIRS) + len(REQUIRED_FILES)
    print(f"  required roots: {n - missing}/{n} present")
    for rel in COVER_SETS:
        d = ROOT / rel
        if not d.is_dir():
            fail(f"missing cover set: {rel}/")
            continue
        k = len([p for p in d.iterdir() if p.name.startswith("IJ-")])
        status = "ok" if k == 62 else "FAIL"
        if k != 62:
            fail(f"cover set {rel}/ holds {k} IJ-* files, expected 62")
        print(f"  cover set {rel}: {k}/62 {status}")


def read_source(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        return path.read_text(encoding="gbk")


def iter_package_py() -> list[Path]:
    out = []
    for p in ROOT.rglob("*.py"):
        rel = p.relative_to(ROOT).as_posix()
        if rel == "reproduce.py":
            continue  # this script itself
        if any(part in p.parts for part in (".git", ".review_tmp", ".venv", ".venv_hf")):
            continue
        out.append(p)
    out.sort()
    return out


def check_syntax(py_files: list[Path]) -> dict[str, ast.Module]:
    section("2. Script syntax (AST parse; nothing executed)")
    trees: dict[str, ast.Module] = {}
    bad = 0
    for p in py_files:
        rel = p.relative_to(ROOT).as_posix()
        try:
            trees[rel] = ast.parse(read_source(p), filename=str(p))
        except (SyntaxError, UnicodeDecodeError, OSError) as e:
            fail(f"parse error in {rel}: {e}")
            bad += 1
    print(f"  parsed {len(py_files) - bad}/{len(py_files)} shipped .py files")
    return trees


def shipped_names() -> set[str]:
    """Top-level names importable from inside the package's own scopes."""
    names: set[str] = {p.stem for p in ROOT.glob("*.py")} | {"ablation", "data"}
    dirs = [
        ROOT / "scripts",
        ROOT / "comparison" / "scripts",
        ROOT / "comparison" / "baselines",
        ROOT / "comparison" / "detectors",
        ROOT / "ablation" / "scripts",
        ROOT / "data" / "raw_records",
    ]
    for d in dirs:
        if not d.is_dir():
            continue
        for p in d.rglob("*.py"):
            rel = p.relative_to(ROOT).as_posix()
            if rel.startswith("ablation/scripts/kit_overlay/"):
                continue  # overlay fragment: not importable from runner scopes
            names.add(p.stem)
            names.add(p.parent.name)  # e.g. from scripts.x import y
    return names


def check_imports(trees: dict[str, ast.Module]) -> None:
    section("3. Import analysis (informational; see README *Dependencies*)")
    names = shipped_names()
    buckets: dict[str, set[str]] = {}
    for rel, tree in trees.items():
        if rel.startswith("ablation/scripts/kit_overlay/"):
            continue  # overlay fragment: the analyzed tree ships it separately
        for node in ast.walk(tree):
            tops: list[str] = []
            if isinstance(node, ast.Import):
                tops = [a.name.split(".")[0] for a in node.names]
            elif isinstance(node, ast.ImportFrom):
                if node.level == 0 and node.module:
                    tops = [node.module.split(".")[0]]
                # relative imports are intra-package by construction
            for top in tops:
                if top in names:
                    bucket = "package-internal"
                elif top in KIT_OVERLAY_NAMES:
                    bucket = "kit-overlay"
                elif top in NOT_SHIPPED_DOCUMENTED:
                    bucket = "not shipped (documented)"
                elif top in STDLIB:
                    bucket = "stdlib"
                elif top in THIRD_PARTY:
                    bucket = "external (pip)"
                else:
                    bucket = "unexpected"
                buckets.setdefault(bucket, set()).add(top)
    unexpected = buckets.pop("unexpected", set())
    for bucket in sorted(buckets):
        if bucket == "_all":
            continue
        vals = ", ".join(sorted(buckets[bucket]))
        print(f"  {bucket:<28}: {vals}")
    kit = buckets.get("kit-overlay", set())
    ns = buckets.get("not shipped (documented)", set())
    if kit:
        print("  note: kit-overlay modules ship only under "
              "ablation/scripts/kit_overlay/ (overlay for the original repo tree)")
    if ns:
        print("  note: not-shipped modules are listed in the root README's "
              "*Dependencies* section")
    if unexpected:
        fail(f"imports neither shipped nor documented: {', '.join(sorted(unexpected))}")


def check_gzip() -> None:
    section("4. Gzip integrity (every shipped .gz record)")
    total = 0
    bad = 0
    nonzero_mtime = 0
    for p in ROOT.rglob("*.gz"):
        if any(part in p.parts for part in (".git", ".review_tmp", ".venv", ".venv_hf")):
            continue
        total += 1
        try:
            with p.open("rb") as f:
                head = f.read(10)
            if len(head) < 10 or head[:2] != b"\x1f\x8b":
                fail(f"not a gzip file: {p.relative_to(ROOT).as_posix()}")
                bad += 1
                continue
            if int.from_bytes(head[4:8], "little") != 0:
                nonzero_mtime += 1
            with gzip.open(p, "rb") as g:
                while g.read(1 << 20):
                    pass
        except (OSError, EOFError, gzip.BadGzipFile) as e:
            fail(f"gzip error in {p.relative_to(ROOT).as_posix()}: {e}")
            bad += 1
    print(f"  {total - bad}/{total} .gz records decompress cleanly")
    print(f"  gzip headers with nonzero mtime: {nonzero_mtime} (info only)")


def run_verifiers() -> None:
    for i, (rel, marker) in enumerate(VERIFIERS, start=5):
        section(f"{i}. {rel}")
        try:
            proc = subprocess.run(
                [sys.executable, "-B", "-X", "utf8", rel],
                cwd=str(ROOT),
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=900,
            )
        except subprocess.TimeoutExpired:
            fail(f"{rel}: timed out after 900 s")
            continue
        out = (proc.stdout or "") + (proc.stderr or "")
        tail = "\n".join((proc.stdout or "").strip().splitlines()[-4:])
        for line in tail.splitlines():
            print(f"  | {line}")
        ok = proc.returncode == 0 and marker in (proc.stdout or "") \
            and "[FAIL]" not in (proc.stdout or "")
        if not ok:
            for line in out.strip().splitlines()[-12:]:
                print(f"  | {line}")
            fail(f"{rel}: exit={proc.returncode}, marker '{marker}' "
                 f"{'found' if marker in (proc.stdout or '') else 'MISSING'}")
        else:
            print(f"  exit=0, marker '{marker}' found -> PASS")


def main() -> int:
    print("AsymStego release package — reproducibility check")
    print(f"root: {ROOT}")
    check_presence()
    py_files = iter_package_py()
    trees = check_syntax(py_files)
    check_imports(trees)
    check_gzip()
    run_verifiers()
    section("Summary")
    if FAILURES:
        print(f"RESULT: FAIL — {len(FAILURES)} problem(s)")
        for m in FAILURES:
            print(f"  - {m}")
        return 1
    print("RESULT: PASS — offline records verified; online experiment runners need the documented runtime.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
