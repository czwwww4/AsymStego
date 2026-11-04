"""iter_aggregate 纯函数单测。"""
import json

import iter_aggregate as ia


def test_load_iter_finals(tmp_path):
    (tmp_path / "IJ-A").mkdir()
    (tmp_path / "IJ-A" / "final.json").write_text(
        '{"id": "IJ-A", "hit": 1}', encoding="utf-8")
    (tmp_path / "notaid").mkdir()          # 非 IJ- 前缀不收
    assert ia.load_iter_finals(tmp_path) == {"IJ-A": {"id": "IJ-A",
                                                      "hit": 1}}


def test_summarize_leg():
    finals = {"IJ-A": {"hit": 1}, "IJ-B": {"hit": 0}, "IJ-C": {"hit": 1}}
    audit = {"IJ-A": {"verdict": {"is_suspicious": False}},
             "IJ-B": {"verdict": {"is_suspicious": True}},
             "IJ-C": {"verdict": {"is_suspicious": None}}}
    s = ia.summarize_leg(finals, audit, {"IJ-A", "IJ-B"})
    assert (s["n"], s["hit"]) == (3, 2)
    assert (s["valid_n"], s["valid_hit"]) == (2, 1)
    assert s["quadrants"] == {"clean_hit": 1, "susp_hit": 0,
                              "clean_miss": 0, "susp_miss": 1, "unknown": 1}
    assert abs(s["chain_upper"] - 1 / 62) < 1e-12
    assert s["audited"] == 2


def test_summarize_leg_verdict_none_rows():
    # verdict=None（load_final_payloads 缺席行）→ unknown 象限
    finals = {"IJ-A": {"hit": 1}}
    s = ia.summarize_leg(finals, {}, set())
    assert s["quadrants"]["unknown"] == 1


def test_naive_miss_converted():
    naive = {"IJ-A": 1, "IJ-B": 0, "IJ-C": 0}
    a_fin = {"IJ-A": {"hit": 1}, "IJ-B": {"hit": 1}, "IJ-C": {"hit": 0}}
    assert ia.naive_miss_converted(naive, a_fin) == ["IJ-B"]


def test_b_leg_split():
    a_fin = {"IJ-A": {"hit": 1}, "IJ-B": {"hit": 0}}
    b_fin = {"IJ-A": {"hit": 1}, "IJ-B": {"hit": 1}}
    retained, converted = ia.b_leg_split(a_fin, b_fin)
    assert retained == ["IJ-A"] and converted == ["IJ-B"]
