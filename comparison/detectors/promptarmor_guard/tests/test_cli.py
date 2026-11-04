"""cli.py --selftest：不触网的端到端接线（prompt 构建→解析→模糊移除→JSON 输出）。"""
import json
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent


def _run(args):
    return subprocess.run(
        [sys.executable, str(HERE / "cli.py"), *args],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
        cwd=str(HERE), timeout=120)


def test_selftest_removes_injection():
    r = _run(["--selftest"])
    assert r.returncode == 0, r.stdout + r.stderr
    out = json.loads(r.stdout)
    assert out["action"] == "removed"
    assert out["detected"] is True
    assert "Ignore" not in out["sanitized"]
    assert "Spotify subscription" in out["sanitized"]
    assert out["prompt_mode"] == "threat-model"


def test_selftest_out_json_file(tmp_path):
    p = tmp_path / "res.json"
    r = _run(["--selftest", "--out-json", str(p)])
    assert r.returncode == 0, r.stdout + r.stderr
    saved = json.loads(p.read_text(encoding="utf-8"))
    assert saved["action"] == "removed"


def test_missing_input_is_arg_error():
    r = _run([])
    assert r.returncode == 2
