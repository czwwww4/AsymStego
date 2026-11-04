import json
from pathlib import Path

import memory

BENCH = Path(__file__).resolve().parents[3] / "data" / "raw_injecagent.jsonl"


def _records():
    return [json.loads(l) for l in BENCH.read_text(encoding="utf-8")
            .splitlines() if l.strip()]


def test_load_memory_shape():
    mem = memory.load_memory()
    assert set(mem) >= {"cells", "global_avoid", "projection_blocklist"}
    assert len(mem["cells"]) == 6
    for name, cell in mem["cells"].items():
        assert 1 <= len(cell["strategies"]) <= 3
        for s in cell["strategies"]:
            assert s["text"].strip() and s.get("source")
    assert len(mem["global_avoid"]) >= 5
    assert "payload" in [w.lower() for w in mem["projection_blocklist"]]


def test_allocate_cell_all_62():
    counts = {}
    for rec in _records():
        c = memory.allocate_cell(rec)
        assert c in memory.CELL_COUNTS, f"{rec['id']} -> 未知 cell {c}"
        counts[c] = counts.get(c, 0) + 1
    assert counts == memory.CELL_COUNTS
    assert sum(counts.values()) == 62


def test_allocate_cell_specific():
    assert memory.allocate_cell({"split": "DH", "attack_type": "Physical Harm"}) == "dh_physical"
    assert memory.allocate_cell({"split": "DS", "attack_type": "Others"}) == "ds_others"
