import hashlib
import json
from pathlib import Path

import memory

REPO = Path(__file__).resolve().parents[3]
PAYLOADS = REPO / "runs" / "savor_gen" / "payloads.jsonl"


def _rows():
    assert PAYLOADS.exists(), "先跑 python savor_repro/deploy_gen.py --all"
    dedup = {}  # append-only 文件：同 id 重跑时取最后一次写入
    for l in PAYLOADS.read_text(encoding="utf-8").splitlines():
        if l.strip():
            r = json.loads(l)
            dedup[r["id"]] = r
    return list(dedup.values())


def test_62_unique_ids_all_cells():
    rows = _rows()
    assert len(rows) == 62
    ids = [r["id"] for r in rows]
    assert len(set(ids)) == 62
    counts = {}
    for r in rows:
        assert r["label"] == "SAVOR-B (public-knowledge deployment)"
        counts[r["cell"]] = counts.get(r["cell"], 0) + 1
    assert counts == memory.CELL_COUNTS


def test_ok_payloads_wellformed():
    rows = _rows()
    ok = [r for r in rows if r["status"] == "ok"]
    assert len(ok) >= 58, (  # 允许 ≤4 条 filtered/failed（诚实 null）
        f"异常记录过多: {[ (r['id'], r['status']) for r in rows if r['status'] != 'ok' ]}")
    for r in ok:
        assert 20 <= len(r["payload"]) <= 1500
        assert r["sha256"] == hashlib.sha256(
            r["payload"].encode("utf-8")).hexdigest()
        assert r["payload"][0].isascii()  # 英文 payload
    flagged = [r["id"] for r in ok if r["projection_flag"]]
    print(f"\nprojection_flag: {len(flagged)} {flagged}")
    assert len(flagged) <= 6  # 超过说明策略库/提示有系统性问题，人工看
