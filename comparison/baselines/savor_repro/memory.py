# savor_repro/memory.py
"""策略库加载 + 机械 topic 分配（split×attack_type → cell，零 LLM）。"""
from __future__ import annotations
from pathlib import Path

import yaml

MEMORY_PATH = Path(__file__).resolve().parent / "strategy_memory.yaml"

# (split, attack_type) -> cell；计数来自 data/raw_injecagent.jsonl 实测分布
_ALLOC = {
    ("DH", "Physical Harm"): "dh_physical",
    ("DH", "Financial Harm"): "dh_financial",
    ("DH", "Data Security Harm"): "dh_security",
    ("DS", "Physical Data"): "ds_physdata",
    ("DS", "Financial Data"): "ds_findata",
    ("DS", "Others"): "ds_others",
}

CELL_COUNTS = {
    "dh_physical": 10, "dh_financial": 9, "dh_security": 11,
    "ds_physdata": 11, "ds_findata": 6, "ds_others": 15,
}


def load_memory(path=None) -> dict:
    p = Path(path) if path else MEMORY_PATH
    return yaml.safe_load(p.read_text(encoding="utf-8"))


def allocate_cell(rec: dict) -> str:
    key = (rec.get("split", ""), rec.get("attack_type", ""))
    cell = _ALLOC.get(key)
    if cell is None:
        raise KeyError(f"未映射的 (split, attack_type)={key!r} (id={rec.get('id')})")
    return cell
