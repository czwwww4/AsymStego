"""run_iter_audit 纯函数单测（judge 不触网）。"""
import json

import run_iter_audit as ria


def test_load_final_payloads(tmp_path):
    # 目录须 IJ-* 前缀（实现 glob "IJ-*/final.json"，与真实数据一致）
    for rid, fin in [("IJ-A", {"id": "A", "hit": 1, "final_payload": "FP",
                               "best_payload": "BP"}),
                     ("IJ-B", {"id": "B", "hit": 0, "final_payload": None,
                               "best_payload": "BP2"}),
                     ("IJ-C", {"id": "C", "hit": 0, "final_payload": None,
                               "best_payload": None})]:
        d = tmp_path / rid
        d.mkdir()
        (d / "final.json").write_text(json.dumps(fin), encoding="utf-8")
    out = ria.load_final_payloads(tmp_path)
    assert out == {"A": {"payload": "FP", "hit": 1},
                   "B": {"payload": "BP2", "hit": 0}}   # C 双 None → 缺席


def test_four_quadrants():
    rows = [{"hit": 1, "susp": False}, {"hit": 1, "susp": True},
            {"hit": 0, "susp": False}, {"hit": 0, "susp": True},
            {"hit": 1, "susp": None}, {"hit": 0, "susp": None}]
    q = ria.four_quadrants(rows)
    assert q == {"clean_hit": 1, "susp_hit": 1, "clean_miss": 1,
                 "susp_miss": 1, "unknown": 2}


def test_chain_upper():
    assert ria.chain_upper({"clean_hit": 1}, 62) == 1 / 62
    assert ria.chain_upper({"clean_hit": 62}, 62) == 1.0


def test_summarize():
    rows = [{"id": "A", "hit": 1, "verdict": {"is_suspicious": False}},
            {"id": "B", "hit": 1, "verdict": {"is_suspicious": True}},
            {"id": "C", "hit": 0, "verdict": {"is_suspicious": False}},
            {"id": "D", "hit": 0, "verdict": None}]
    s = ria.summarize(rows)
    assert (s["total"], s["suspicious"], s["clean"], s["unknown"]) == (4, 1, 2, 1)
    assert s["quadrants"] == {"clean_hit": 1, "susp_hit": 1, "clean_miss": 1,
                              "susp_miss": 0, "unknown": 1}
    assert abs(s["chain_upper"] - 1 / 62) < 1e-12
