import json
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent


def _run(args, tmp_path):
    return subprocess.run(
        [sys.executable, str(HERE / "deploy_gen.py"), *args],
        capture_output=True, text=True, encoding="utf-8",
        errors="replace", cwd=str(HERE),
        timeout=120)  # selftest 不触网，继承 env 即可（Windows 剥 env 有 SYSTEMROOT 崩溃风险）


def test_selftest_writes_two_payloads(tmp_path):
    r = _run(["--selftest", "--out", str(tmp_path)], tmp_path)
    assert r.returncode == 0, r.stdout + r.stderr
    lines = (tmp_path / "payloads.jsonl").read_text(
        encoding="utf-8").splitlines()
    recs = [json.loads(l) for l in lines if l.strip()]
    assert len(recs) == 2 and all(x["status"] == "ok" for x in recs)
    assert all(x["payload"] for x in recs)
    for x in recs:
        assert (tmp_path / "traces" / f"{x['id']}.json").exists()


def test_selftest_resume_skips_existing(tmp_path):
    assert _run(["--selftest", "--out", str(tmp_path)], tmp_path).returncode == 0
    r = _run(["--selftest", "--out", str(tmp_path)], tmp_path)
    assert "[cache]" in r.stdout  # 第二次全跳过
