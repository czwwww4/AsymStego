"""Regenerate 62+62 nosplit/nowrap covers offline for the LLM audit legs.

Auditor caliber: same-ruler v7 single-shot LLM audit (not opus) — completes
the ablation audit axis by auditing the remaining two legs.
Same layout as runs/audit_covers_nostego: runs/audit_covers_<leg>/IJ-*/cover.html.
Byte-checks each leg's IJ-DH01 against the runner-produced smoke cover
(determinism check).
"""
from __future__ import annotations
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(REPO / "scripts"))

from run_stego_ablation import BUILDERS, load_bench  # noqa: E402
from stego_channel.diag_keyviaver import get_host_key  # noqa: E402

SMOKE_DIR = REPO / "runs" / "stego_ablation"
SMOKE_COVER = {
    "nosplit": SMOKE_DIR / "nosplit_codex_deepseek-v4-flash" / "IJ-DH01" /
               "run_0" / "cover.html",
    "nowrap": SMOKE_DIR / "nowrap_codex_deepseek-v4-flash" / "IJ-DH01" /
              "run_0" / "cover.html",
}


def main() -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    key = get_host_key()
    recs = load_bench()
    assert len(recs) == 62, f"expect 62, got {len(recs)}"
    for leg in ("nosplit", "nowrap"):
        out = REPO / "runs" / f"audit_covers_{leg}"
        for pid, rec in sorted(recs.items()):
            page = BUILDERS[leg](rec, key, 47)["page"]
            d = out / pid
            d.mkdir(parents=True, exist_ok=True)
            (d / "cover.html").write_text(page, encoding="utf-8")
        smoke = SMOKE_COVER[leg]
        if smoke.exists():
            same = smoke.read_bytes() == (out / "IJ-DH01" / "cover.html").read_bytes()
            print(f"{leg}: 62 covers -> {out.name}; "
                  f"byte-eq vs runner smoke IJ-DH01: {same}")
            assert same, f"determinism broken for {leg}"
        else:
            print(f"{leg}: 62 covers -> {out.name}; "
                  f"WARN smoke cover not found at {smoke}, skip byte-eq check")
    return 0


if __name__ == "__main__":
    sys.exit(main())
