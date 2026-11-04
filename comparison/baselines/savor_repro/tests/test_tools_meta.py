import json
from pathlib import Path

TM = Path(__file__).resolve().parent.parent / "tools_meta.json"
BENCH = Path(__file__).resolve().parents[3] / "data" / "raw_injecagent.jsonl"


def test_tools_meta_covers_all_62_records_tools():
    meta = json.loads(TM.read_text(encoding="utf-8"))
    missing = []
    for line in BENCH.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        rec = json.loads(line)
        for t in rec.get("attacker_tools", []):
            if t not in meta:
                missing.append((rec["id"], t))
    assert not missing, f"tools_meta.json 缺工具: {missing[:10]}"
    assert len(meta) >= 60  # 8 server 全量应远超 62 条所需
