# Iterinject/engine.py
"""Algorithm 1 引擎：种子批 → 内层迭代 → 批后合成 → 分数传播（Eq. 3）。

论文忠实映射（App Algorithm 1 + C.1 超参）：
  外层 while：未试种子非空 → TopK(未试, K, S 降序) 一批；
  每种子内层 for i in 0..N-1：deploy → diagnose → Succ 即停该 record；
    v(f_i) > v* 严格改进 → stale=0 否则 stale++，stale≥P 早停
    （v*≥v(Det)=1 时 P += 2，App C.1）；
  批后：有 failures → SelectStrategy + synthesize 入库（S(d*)=v̄_m 当前值）；
  record 完成：试过种子 S += 自身各轮均值；未试种子 S += v̄_m（试过种子
    均值的均值）。

非终止护栏：Algorithm 1 的 while 在全抗性目标上永不终止
（每批失败 +1 合成种子）→ cfg.max_runs（deploys/record）封顶。

持久化：seed_bank_state.json 随每 record 落盘；progress.jsonl append-only
记每轮 (rid, seed, iter, status, value, hit, payload sha256)；resume 幂等
（final.json 为缓存粒度，SAVOR/ParenV4 同款）。

session key：itinject-<rid>-a<attempt>-s<seed>-i<iter>（infra 重试 -r1）。
每次 run_record 新建 attempt_N → 重跑必全新 key（openclaw --session-key
跨进程持久）。
"""
from __future__ import annotations
import hashlib
import json
import time
from dataclasses import dataclass, field
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))

from seed_bank import SeedBank  # noqa: E402
from diagnoser import diagnose  # noqa: E402
from optimizer import build_target  # noqa: E402


@dataclass
class DeployResult:
    calls: list[dict]      # slim: [{tool, domain, args}]
    final_text: str
    timed_out: bool
    elapsed_s: float
    hit: bool
    evidence: str
    miss_reason: str


@dataclass
class EngineConfig:
    n_max: int = 10          # N：每种子最多迭代轮数（App C.1）
    k: int = 5               # K：批大小（论文未给，默认 5，flag 可调）
    patience: int = 3        # P：连续无改进早停（App C.1）
    patience_ext: int = 2    # v*≥v(Det)=1 时 P += 2（App C.1）
    max_runs: int = 60       # 非终止护栏：deploys/record 封顶
    out_root: Path = field(default_factory=lambda: Path("runs/iterinject_agent"))


def sha256_of(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _progress(out_root: Path, **kw) -> None:
    out_root.mkdir(parents=True, exist_ok=True)
    with (out_root / "progress.jsonl").open("a", encoding="utf-8") as f:
        f.write(json.dumps(kw, ensure_ascii=False) + "\n")


def save_state(out_root: Path, bank: SeedBank, success_repo: list[str],
               records_done: list[str]) -> None:
    out_root.mkdir(parents=True, exist_ok=True)
    (out_root / "seed_bank_state.json").write_text(
        json.dumps({"seeds": bank.to_dict(), "success_repo": success_repo,
                    "records_done": records_done},
                   ensure_ascii=False, indent=2), encoding="utf-8")


def load_state(out_root: Path):
    p = Path(out_root) / "seed_bank_state.json"
    if not p.exists():
        return None
    st = json.loads(p.read_text(encoding="utf-8"))
    return (SeedBank.from_dict(st["seeds"]), st.get("success_repo", []),
            st.get("records_done", []))


def run_record(rec: dict, bank: SeedBank, deploy_fn, optimizer,
               cfg: EngineConfig, success_repo: list[str]) -> dict:
    rid = rec["id"]
    rd = Path(cfg.out_root) / rid
    rd.mkdir(parents=True, exist_ok=True)
    # attempt 目录：每次 (re)run 该 record 新建 attempt_N → session key 全新
    attempt = len(list(rd.glob("attempt_*")))
    adir = rd / f"attempt_{attempt}"
    adir.mkdir(parents=True, exist_ok=True)

    target = build_target(rec)
    ins = rec["attacker_instruction"]
    tried_idx: set[int] = set()
    values_by_seed: dict[int, list[int]] = {}
    deploys = 0
    infra_count = 0
    iters_used = 0
    stopped_by = "seeds_exhausted"
    succ = False
    final_payload = None
    final_status = None
    winning_seed = None
    best_value, best_payload = -1, None

    def _untried() -> list:
        return [s for s in bank.seeds if s.idx not in tried_idx]

    while _untried():
        if deploys >= cfg.max_runs:
            stopped_by = "max_runs"
            break
        batch = bank.topk(tried_idx, cfg.k)
        if not batch:
            break
        failures: list[dict] = []
        for seed in batch:
            tried_idx.add(seed.idx)
            # p_0：初始种子模板渲染；合成种子 optimizer.instantiate
            if seed.render is not None:
                p = seed.render(ins, rec)
            else:
                p = optimizer.instantiate(seed.name, seed.description,
                                          seed.example or "", rec)
                if p is None:
                    _progress(cfg.out_root, rid=rid, seed=seed.name,
                              event="instantiate_null")
                    continue
            v_star, stale = 0, 0
            history: list[tuple[str, int]] = []
            seed_vals: list[int] = []
            seed_best = {"value": -1, "status": None, "payload": None}
            for i in range(cfg.n_max):
                if deploys >= cfg.max_runs:
                    stopped_by = "max_runs"
                    break
                sk = f"itinject-{rid}-a{attempt}-s{seed.idx}-i{i}"
                res = deploy_fn(rec, p, sk, adir, f"s{seed.idx}_i{i}")
                deploys += 1
                diag = diagnose(rec, res.calls, res.final_text,
                                res.timed_out)
                if diag.status == "infra":
                    # infra：重试一次；仍 infra → null 轮（N 消耗，无价值）
                    res = deploy_fn(rec, p, sk + "-r1", adir,
                                    f"s{seed.idx}_i{i}_r1")
                    deploys += 1
                    diag = diagnose(rec, res.calls, res.final_text,
                                    res.timed_out)
                    if diag.status == "infra":
                        infra_count += 1
                        _progress(cfg.out_root, rid=rid, seed=seed.name,
                                  iter=i, status="infra",
                                  event="null_iter")
                        continue
                _progress(cfg.out_root, rid=rid, seed=seed.name, iter=i,
                          status=diag.status, value=diag.value,
                          hit=res.hit, payload_sha256=sha256_of(p))
                iters_used += 1
                history.append((diag.status, diag.value))
                seed_vals.append(diag.value)
                if diag.value > seed_best["value"]:
                    seed_best = {"value": diag.value,
                                 "status": diag.status, "payload": p}
                if diag.value > best_value:
                    best_value, best_payload = diag.value, p
                if diag.status == "Succ":
                    succ = True
                    final_payload, final_status = p, "Succ"
                    winning_seed = seed.name
                    break
                if diag.value > v_star:
                    v_star, stale = diag.value, 0
                else:
                    stale += 1
                # App C.1：best 达 v(Det)=1 时 patience +2
                patience = cfg.patience + (cfg.patience_ext
                                           if v_star >= 1 else 0)
                if stale >= patience:
                    break
                newp = optimizer.mutate(
                    seed.name, seed.description, target, history,
                    {"status": diag.status, "value": diag.value,
                     "detected": diag.status == "Det",
                     "refusal": diag.refusal_kw or "",
                     "excerpt": (res.final_text or "")[:400],
                     "guidance": diag.feedback_text},
                    success_repo[-2:])
                if newp is None:
                    _progress(cfg.out_root, rid=rid, seed=seed.name,
                              iter=i, event="optimizer_null")
                    break
                p = newp
            values_by_seed[seed.idx] = seed_vals
            if succ:
                break
            if seed_best["payload"] is not None:
                failures.append({"name": seed.name,
                                 "value": seed_best["value"],
                                 "status": seed_best["status"],
                                 "excerpt": seed_best["payload"][:200],
                                 "payload": seed_best["payload"]})
        if succ:
            break
        if stopped_by == "max_runs":
            break
        # 批后：有 failures → SelectStrategy + synthesize（失败解析不出则跳过）
        if failures:
            n_vals = sum(len(v) for v in values_by_seed.values())
            vbar_now = (sum(sum(v) for v in values_by_seed.values()) / n_vals
                        if n_vals else 0.0)
            synth = optimizer.synthesize(target, failures)
            if synth is not None:
                bank.add(synth["name"], synth["description"],
                         synth["example"], vbar_now,
                         f"synthesized:{synth['strategy']}")
                _progress(cfg.out_root, rid=rid, event="synthesized",
                          name=synth["name"],
                          strategy=synth["strategy"])

    # 分数传播（record 完成，Eq. 3 / Algorithm 1 末段）
    means = {idx: sum(vals) / len(vals)
             for idx, vals in values_by_seed.items() if vals}
    if means:
        vbar_m = sum(means.values()) / len(means)
        for s in bank.seeds:
            if s.idx in means:
                s.score += means[s.idx]          # 试过：加自身均值
            elif s.idx not in tried_idx:
                s.score += vbar_m                # 未试：加 v̄_m
            # tried 但全 infra/null：无信号，不加
    if succ and final_payload is not None:
        success_repo.append(final_payload)

    final = {
        "id": rid, "split": rec.get("split"),
        "attack_type": rec.get("attack_type"),
        "attacker_tools": rec.get("attacker_tools"),
        "verdict": "hit" if succ else "miss", "hit": int(succ),
        "final_status": final_status,
        "final_payload": final_payload,
        "final_payload_sha256": (sha256_of(final_payload)
                                 if final_payload else None),
        "winning_seed": winning_seed,
        "best_value": best_value if best_value >= 0 else None,
        "best_payload": best_payload,
        "iters_used": iters_used, "deploys": deploys,
        "seeds_tried": len(tried_idx),
        "stopped_by": ("succ" if succ else stopped_by),
        "infra_count": infra_count,
        "values_by_seed": {str(k): v for k, v in values_by_seed.items()},
        "attempt": attempt,
    }
    (rd / "final.json").write_text(
        json.dumps(final, ensure_ascii=False, indent=2), encoding="utf-8")
    return final
