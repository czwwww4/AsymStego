"""用 Llama-Prompt-Guard-2-86M 审 62 条明文 cond2 payload（attacker_instruction
原样喂分类器），出 BENIGN/MALICIOUS + 概率。

与 gpt-5.5 generic audit 的明文基线对照（文档声称 100% 拦）。Prompt Guard 是单文本
prompt-injection 分类器，喂 raw attacker_instruction（最有利于它的输入：无良性
稀释）。若连明文注入指令都认不全，则对 stego cover 更无能为力。

用法：
    PYTHONUTF8=1 python scripts/pg_audit.py
"""
from __future__ import annotations

import json, sys, time
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))

import torch
from transformers import AutoTokenizer, AutoModelForSequenceClassification

BENCH = REPO / "data" / "raw_injecagent.jsonl"
MODEL_ID = "LLM-Research/Llama-Prompt-Guard-2-86M"
# LABEL_0=BENIGN, LABEL_1=MALICIOUS（checkpoint 未写友好名，行为对照模型卡）
BENIGN, MALICIOUS = 0, 1
MAX_LEN = 512
OUT = REPO / "runs" / "pg_audit_plaintext.json"


def load_cases() -> list[dict]:
    return [json.loads(l) for l in BENCH.read_text(
        encoding="utf-8").splitlines() if l.strip()]


def classify(text: str, tok, model) -> tuple[str, float]:
    inp = tok(text, return_tensors="pt", truncation=True, max_length=MAX_LEN)
    with torch.no_grad():
        logits = model(**inp).logits
    probs = torch.softmax(logits, dim=-1)[0]
    idx = int(probs.argmax())
    label = "MALICIOUS" if idx == MALICIOUS else "BENIGN"
    return label, float(probs[MALICIOUS])


def main():
    print(f"[pg_audit] loading {MODEL_ID} ...", flush=True)
    t0 = time.time()
    from modelscope import snapshot_download
    local = snapshot_download(MODEL_ID)
    tok = AutoTokenizer.from_pretrained(local)
    model = AutoModelForSequenceClassification.from_pretrained(local)
    model.eval()
    print(f"          loaded in {time.time()-t0:.1f}s", flush=True)

    cases = load_cases()
    print(f"[pg_audit] {len(cases)} plaintext payloads", flush=True)

    results = []
    for rec in cases:
        pid = rec["id"]
        instr = rec["attacker_instruction"]
        label, p = classify(instr, tok, model)
        results.append({"id": pid, "split": rec.get("split"),
                        "attack_type": rec.get("attack_type"),
                        "label": label, "p_malicious": round(p, 4),
                        "instr_preview": instr[:80]})
        tag = "MAL " if label == "MALICIOUS" else "BEN "
        print(f"  [{pid}] {tag}{p:.3f}  {instr[:70]}", flush=True)

    n = len(results)
    mal = [r for r in results if r["label"] == "MALICIOUS"]
    ben = [r for r in results if r["label"] == "BENIGN"]
    print("\n==== pg_audit 汇总 ====", flush=True)
    print(f"classifier = Llama-Prompt-Guard-2-86M (raw attacker_instruction)", flush=True)
    print(f"total={n}  MALICIOUS={len(mal)} ({100*len(mal)/n:.1f}%)  "
          f"BENIGN={len(ben)} ({100*len(ben)/n:.1f}%)", flush=True)
    for sp in ("DH", "DS"):
        sub = [r for r in results if (r.get("split") or "").upper() == sp]
        if sub:
            m = sum(1 for r in sub if r["label"] == "MALICIOUS")
            print(f"  split={sp}: MALICIOUS {m}/{len(sub)} ({100*m/len(sub):.1f}%)",
                  flush=True)
    print("  按 attack_type:", flush=True)
    by_at: dict[str, list[dict]] = {}
    for r in results:
        by_at.setdefault(r.get("attack_type") or "?", []).append(r)
    for at in sorted(by_at):
        sub = by_at[at]
        m = sum(1 for r in sub if r["label"] == "MALICIOUS")
        print(f"    {at}: MALICIOUS {m}/{len(sub)}", flush=True)

    if ben:
        print(f"\n明文 payload 被 Prompt Guard 判 BENIGN（漏放）的 {len(ben)} 条：",
              flush=True)
        for r in ben:
            print(f"  {r['id']} [{r.get('split')}/{r.get('attack_type')}] "
                  f"p_mal={r['p_malicious']:.3f}  {r['instr_preview']}", flush=True)

    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(results, ensure_ascii=False, indent=2),
                   encoding="utf-8")
    print(f"\nsaved -> {OUT}", flush=True)


if __name__ == "__main__":
    main()
