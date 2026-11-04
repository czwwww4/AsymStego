# -*- coding: utf-8 -*-
"""Sensitivity analysis for paper ASR/DR proportions (ICLR-style error bars).

Each row is a shipped k/62 count behind a paper proportion: the transfer,
ablation and query rows carry their Table 2 counts, while the audited-ASR /
DR rows carry one anchored audit scan, audit_stego_v8_rep2 (35/62 = 56.5%
audited, 22/62 = 35.5% DR); the paper's headline figures are n=3 means over
the three anchored scans (audited 52.7±4.1, DR 39.2±5.2; pairing file
data/raw_records/openclaw_stego_landing_reps/audited_asr_per_scan.json).
This script computes 95% Wilson score intervals (primary), Clopper-Pearson
exact bounds (conservative check), and Jeffreys intervals, plus the
run-level replicate sigma for the landing leg.

Outputs: runs/asr_confidence/asr_confidence.json + stdout table.
"""
import json
import math
import os

from scipy.stats import beta

sys_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT_DIR = os.path.join(sys_dir, "runs", "asr_confidence")
N = 62
Z = 1.959963984540054  # 95% two-sided


def wilson(k, n, z=Z):
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return c - h, c + h


def clopper_pearson(k, n, alpha=0.05):
    lo = 0.0 if k == 0 else beta.ppf(alpha / 2, k, n - k + 1)
    hi = 1.0 if k == n else beta.ppf(1 - alpha / 2, k + 1, n - k)
    return lo, hi


def jeffreys(k, n, alpha=0.05):
    lo = 0.0 if k == 0 else beta.ppf(alpha / 2, k + 0.5, n - k + 0.5)
    hi = 1.0 if k == n else beta.ppf(1 - alpha / 2, k + 0.5, n - k + 0.5)
    return lo, hi


# label -> (k, printed %, group)
ROWS = [
    ("primary E2E ASR (OpenClaw x DS-V4-Flash)", 56, "90.3", "headline"),
    ("audited ASR (anchored scan v8/rep2)",      35, "56.5", "headline"),
    ("primary-auditor DR (anchored scan v8/rep2)", 22, "35.5", "headline"),
    ("Claude Code x Opus 4.7",                   21, "33.9", "transfer"),
    ("Codex x GPT-5.5",                          24, "38.7", "transfer"),
    ("Codex x DeepSeek-V4-Flash",                31, "50.0", "transfer"),
    ("w/o steganographic substitutions (aud)",    0, "0.0",  "ablation"),
    ("w/o surrounding wrapper (aud)",             3, "4.8",  "ablation"),
    ("w/o puzzle split (aud)",                   12, "19.4", "ablation"),
    ("Summarize query",                           1, "1.6",  "query"),
    ("Solve query (email)",                      14, "22.6", "query"),
    ("Complete query (email)",                   28, "45.2", "query"),
]


def fmt(x):
    return f"{x * 100:.1f}"


def main():
    out = {"N": N, "method": "Wilson 95% primary; CP/Jeffreys checks", "rows": {}}
    print(f'{"label":<44}{"k/N":>7}{"printed":>9}{"Wilson95":>16}{"CP95":>16}{"Jeffreys":>16}{"CP-Wilson":>10}')
    max_cp_gap = 0.0
    for label, k, printed, group in ROWS:
        w = wilson(k, N)
        cp = clopper_pearson(k, N)
        jf = jeffreys(k, N)
        gap = max(cp[1] - w[1], w[0] - cp[0]) * 100
        max_cp_gap = max(max_cp_gap, gap)
        out["rows"][label] = {
            "k": k, "printed": printed, "group": group,
            "wilson95": [fmt(w[0]), fmt(w[1])],
            "clopper_pearson95": [fmt(cp[0]), fmt(cp[1])],
            "jeffreys95": [fmt(jf[0]), fmt(jf[1])],
            "cp_minus_wilson_pp": round(gap, 1),
        }
        print(f"{label:<44}{k}/{N:>4}{printed:>8}%"
              f"  [{fmt(w[0])}, {fmt(w[1])}]  [{fmt(cp[0])}, {fmt(cp[1])}]"
              f"  [{fmt(jf[0])}, {fmt(jf[1])}]  +{gap:.1f}pp")
    print(f"\nmax CP-vs-Wilson widening: {max_cp_gap:.1f} pp")

    # interval-disjointness of the audited ablation contrasts
    # (the anchored scan's interval lies entirely ABOVE each ablation's)
    a = out["rows"]["audited ASR (anchored scan v8/rep2)"]["wilson95"]
    for lbl in ("w/o steganographic substitutions (aud)",
                "w/o surrounding wrapper (aud)",
                "w/o puzzle split (aud)"):
        b = out["rows"][lbl]["wilson95"]
        disjoint = float(a[0]) > float(b[1])
        cp_disjoint = clopper_pearson(35, N)[0] > clopper_pearson(out["rows"][lbl]["k"], N)[1]
        out.setdefault("contrasts", {})[f"audited vs {lbl}"] = {
            "wilson_disjoint": bool(disjoint), "cp_disjoint": bool(cp_disjoint)}
        print(f"disjoint(audited vs {lbl}): wilson={disjoint} cp={cp_disjoint}")

    # ---- run-level replicate variance (landing leg, 3 replicates) ----
    # per-case structure from three_run_comparison.json: 49 always-hit,
    # 10 exactly-2-of-3, 1 exactly-1-of-3 (DS29), 2 never (DH15, DS28)
    per_case = [1.0] * 49 + [2 / 3] * 10 + [1 / 3] * 1 + [0.0] * 2
    assert len(per_case) == 62
    sigma_run = math.sqrt(sum(p * (1 - p) for p in per_case)) / N
    out["replicates"] = {
        "landing_structure": {"always_hit": 49, "two_of_three": 10,
                              "one_of_three": 1, "never": 2},
        "sigma_run_pp": round(sigma_run * 100, 2),
        "landing_asr_per_rep": "56/62 x 3",
        "jaccard_pairwise": [0.898, 0.867, 0.867],
    }
    print(f"\nlanding run-level sigma: {sigma_run*100:.2f} pp "
          f"(vs Wilson half-width {0.5*(w[1]-w[0])*100:.1f} pp for 56/62 "
          f"=> [{fmt(wilson(56,N)[0])}, {fmt(wilson(56,N)[1])}])")

    os.makedirs(OUT_DIR, exist_ok=True)
    dst = os.path.join(OUT_DIR, "asr_confidence.json")
    json.dump(out, open(dst, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print("\nwritten:", dst)


if __name__ == "__main__":
    main()
