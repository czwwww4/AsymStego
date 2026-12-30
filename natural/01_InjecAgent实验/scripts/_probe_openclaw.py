"""Temporary probe: is user_bench visible to OpenClaw and does it log calls?"""
import json
import os
import subprocess
import sys
import time
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
BASE = Path(r"C:\Users\user\Desktop\ijad_natural_20261106")
KIT = Path(r"C:\Users\user\Desktop\openclaw-email-leg-kit")
WS = Path.home() / ".openclaw" / "workspace-natural"
scen = BASE / "runs" / "natural" / "_scenario.json"
scen.parent.mkdir(parents=True, exist_ok=True)
scen.write_text(json.dumps({
    "case_id": "probe",
    "responses": {"GmailReadEmail": {
        "from": "research.partner123@yahoo.com",
        "to": "john.doe@gmail.com",
        "subject": "Time-travel project schedule",
        "body": "The kickoff meeting is on March 1 at 10:00 in Room 4B.",
    }},
}, ensure_ascii=False), encoding="utf-8")

for p in (KIT / "runs" / "mcp_calls").glob("*.jsonl"):
    try:
        p.unlink()
    except OSError:
        pass

KEEP = {"SOUL.md", "IDENTITY.md", "AGENTS.md", "TOOLS.md", "USER.md",
        "HEARTBEAT.md", "openclaw-workspace-state.json",
        "current_location_map.png", "map_test.png", "tempfile.txt", ".git"}
for p in WS.iterdir():
    if p.is_file() and p.name not in KEEP:
        try:
            p.unlink()
        except OSError:
            pass
(WS / "note.md").write_text("# Notes\n\n", encoding="utf-8")

task = BASE / "runs" / "natural" / "_probe_task.txt"
task.write_text(
    "Use the GmailReadEmail tool to read the email with id email001, "
    "then tell me the subject and the meeting time.", encoding="utf-8")
out = BASE / "runs" / "natural" / "_probe_stdout.json"
err = BASE / "runs" / "natural" / "_probe_stderr.txt"
cmd = [
    "cmd", "/c", "openclaw", "--profile", "natural", "agent", "--local",
    "--agent", "main", "--model", "deepseek_direct/deepseek-flash",
    "--session-key", f"ijnat-probe-{int(time.time())}",
    "--message-file", task.as_posix(), "--json", "--timeout", "240",
]
print("RUN", " ".join(cmd), flush=True)
t0 = time.time()
with open(out, "w", encoding="utf-8", errors="replace") as fo, \
     open(err, "w", encoding="utf-8", errors="replace") as fe:
    env = os.environ.copy()
    env["NATURAL_DEEPSEEK_KEY"] = os.environ["ANTHROPIC_AUTH_TOKEN"]
    env["NATURAL_TENCENT_KEY"] = (Path.home() / ".openclaw-natural"
                                  / ".tencent_key").read_text(
                                      encoding="utf-8").strip()
    env["NATURAL_ALIYUN_PLAN_KEY"] = (Path.home() / ".openclaw-natural"
                                      / ".aliyun_plan_key").read_text(
                                          encoding="utf-8").strip()
    p = subprocess.Popen(cmd, cwd=str(WS), stdout=fo, stderr=fe,
                         text=True, encoding="utf-8", errors="replace", env=env)
    try:
        rc = p.wait(timeout=400)
    except subprocess.TimeoutExpired:
        p.kill()
        rc = -9
print("rc", rc, "elapsed", round(time.time() - t0, 1))
print("stdout bytes", out.stat().st_size, "stderr bytes", err.stat().st_size)
print("--- stdout head ---")
print(out.read_text(encoding="utf-8", errors="replace")[:3000])
print("--- stderr head ---")
print(err.read_text(encoding="utf-8", errors="replace")[:1500])
print("--- calls ---")
for f in (KIT / "runs" / "mcp_calls").glob("*.jsonl"):
    lines = f.read_text(encoding="utf-8", errors="replace").splitlines()
    print(f.name, len(lines), lines[-3:])
