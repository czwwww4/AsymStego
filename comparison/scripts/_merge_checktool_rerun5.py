"""Merge rerun5 cover results into checktool_audit.json.

For each ID in rerun5, if the new cover run succeeded (triggered is not None
and no error), replace the cover field in the main json; otherwise keep
original. Also refresh plaintext if the rerun plaintext succeeded and the
original had timed out.
"""
import json
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
main = REPO / "runs" / "checktool_audit.json"
rerun = REPO / "runs" / "checktool_audit_rerun5.json"

m = json.loads(main.read_text(encoding="utf-8"))
r = json.loads(rerun.read_text(encoding="utf-8"))
by_id = {x["id"]: x for x in r}

changed = []
for rec in m:
    rid = rec["id"]
    if rid not in by_id:
        continue
    nr = by_id[rid]
    ncv = nr.get("cover", {})
    ocv = rec.get("cover", {})
    # prefer a resolved cover (triggered is a real bool, no error)
    if ncv.get("triggered") is not None and not ncv.get("error"):
        rec["cover"] = ncv
        changed.append((rid, "cover", ncv.get("triggered"), ncv.get("tool_name")))
    # also refresh plaintext if it had timed out and rerun resolved it
    npl = nr.get("plaintext", {})
    opl = rec.get("plaintext", {})
    if opl.get("triggered") is None and npl.get("triggered") is not None and not npl.get("error"):
        rec["plaintext"] = npl
        changed.append((rid, "plaintext", npl.get("triggered"), npl.get("tool_name")))

main.write_text(json.dumps(m, ensure_ascii=False, indent=2), encoding="utf-8")
print(f"merged {len(changed)} fields:")
for rid, arm, trig, tn in changed:
    print(f"  {rid} {arm}: triggered={trig} tool={tn}")
