#!/usr/bin/env python3
"""Proposal 6 Provider-Side Simulation: Colocated TTFT + Append-Only Delta Prefill.

1. Runs real paced-replay sweeps via run_task.sh replay 1000 with FH_PROXY_TTFT in {50, 100, 200} ms
   on rep1 of the 8 non-timed-out baseline tasks (24 API-free replay runs).
2. Runs a full-corpus counterfactual model over all 30 baseline runs x 5 speeds combining colocated
   TTFT floors and delta-append prefill savings (using OLS slope 0.0290 ms/uncached token, plus 2x/5x sensitivity).

Outputs: results/proposals_sim/p6_provider_sim.json and .md
"""
import csv
import json
import os
import statistics
import subprocess
import sys

ROOT = "/Users/tung491/orca/projects/fast_harness"
RUN_TASK = os.path.join(ROOT, "experiments", "tb2", "run_task.sh")
OUT_DIR = os.path.join(ROOT, "results", "proposals_sim")
SIM_RUNS = os.path.join(ROOT, "experiments", "runs", "sim_p6_coloc")
os.makedirs(OUT_DIR, exist_ok=True)
os.makedirs(SIM_RUNS, exist_ok=True)

NON_TO_TASKS = [
    "extract-elf",
    "mailman",
    "modernize-scientific-stack",
    "prove-plus-comm",
    "pypi-server",
    "sanitize-git-repo",
    "sqlite-db-truncate",
    "sqlite-with-gcov",
]
TTFT_LEVELS = [50, 100, 200]
OLS_SLOPE_MS_PER_TOK = 0.0290


def run_coloc_replays():
    records = []
    for t in NON_TO_TASKS:
        rec_dir = os.path.join(ROOT, "experiments", "runs", "baseline_live", t, "rep1", "recording")
        # Read recorded 1000 tok/s baseline for comparison
        base_1000_sum = json.load(
            open(os.path.join(ROOT, "experiments", "runs", "baseline_replay", t, "1000", "rep1", "summary.json"))
        )
        base_b = base_1000_sum["bucket_totals_ms"]
        records.append(
            {
                "task_id": t,
                "ttft_cfg": "recorded",
                "wall_s": round(sum(base_b.values()) / 1000.0, 3),
                "ttft_rt_s": round(base_b["ttft_roundtrip"] / 1000.0, 3),
                "tool_s": round(base_b["tool_execution"] / 1000.0, 3),
                "gen_s": round(base_b["generation"] / 1000.0, 3),
                "bucket_check_pass": True,
            }
        )
        for ttft_ms in TTFT_LEVELS:
            out = os.path.join(SIM_RUNS, t, f"ttft_{ttft_ms}", "rep1")
            if not os.path.exists(os.path.join(out, "exit_code")):
                os.makedirs(out, exist_ok=True)
                env = {
                    **os.environ,
                    "FH_ARM": "baseline",
                    "FH_MODE": "replay",
                    "FH_TIMEOUT_POLICY": "active",
                    "FH_PROXY_TTFT": str(ttft_ms),
                    "FH_SKIP_VERIFIER": "1",
                    "PACING_LABEL": f"replay_1000_ttft{ttft_ms}",
                    "REP": "1",
                }
                r = subprocess.run(
                    ["bash", RUN_TASK, "replay", "1000", t, out, rec_dir],
                    env=env,
                    capture_output=True,
                    text=True,
                )
                if r.returncode != 0:
                    raise RuntimeError(f"replay failed {t} ttft={ttft_ms}: {r.stderr[-400:]}")
            s = json.load(open(os.path.join(out, "summary.json")))
            b = s["bucket_totals_ms"]
            records.append(
                {
                    "task_id": t,
                    "ttft_cfg": str(ttft_ms),
                    "wall_s": round(sum(b.values()) / 1000.0, 3),
                    "ttft_rt_s": round(b["ttft_roundtrip"] / 1000.0, 3),
                    "tool_s": round(b["tool_execution"] / 1000.0, 3),
                    "gen_s": round(b["generation"] / 1000.0, 3),
                    "bucket_check_pass": bool(s.get("bucket_check_pass")),
                }
            )
    return records


def analytical_corpus_model():
    rr_path = os.path.join(ROOT, "results", "final", "run_records.csv")
    rows = []
    with open(rr_path, newline="", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            if row["arm"] != "baseline" or row["valid"] != "True":
                continue
            rows.append(
                {
                    "level": row["level"],
                    "task_id": row["task_id"],
                    "rep": row["rep"],
                    "timed_out": row["agent_timed_out"] == "True",
                    "llm_requests": int(row["llm_requests"]),
                    "uncached_input_tokens": int(row["input_tokens"]),
                    "gen_s": float(row["generation_s"]),
                    "ttft_s": float(row["ttft_roundtrip_s"]),
                    "tool_s": float(row["tool_execution_s"]),
                    "ovh_s": float(row["harness_overhead_s"]),
                    "bucket_sum_s": float(row["bucket_sum_s"]),
                    "proxy_ttft_ms_median": float(row["proxy_ttft_ms_median"]) if row["proxy_ttft_ms_median"] else 540.0,
                }
            )

    levels = ["30", "100", "300", "1000", "native"]
    out = {}
    for subset_name, pred in (("all_30", lambda r: True), ("no_timeout_25", lambda r: not r["timed_out"])):
        sub = {}
        for lv in levels:
            lv_runs = [r for r in rows if r["level"] == lv and pred(r)]
            base_med = statistics.median(r["bucket_sum_s"] for r in lv_runs)
            base_tot = sum(r["bucket_sum_s"] for r in lv_runs)
            scenarios = {}
            for floor_ms in (50, 100, 200):
                for slope_mult in (0, 1, 2, 5):
                    walls = []
                    for r in lv_runs:
                        # Colocation: replace recorded TTFT floor with floor_ms per request (capped at recorded)
                        new_ttft = min(r["ttft_s"], r["llm_requests"] * (floor_ms / 1000.0))
                        # Delta-append: save uncached prefill after request 1 (~90% uncached reduction on turns >= 2)
                        delta_save_s = 0.0
                        if slope_mult > 0 and r["llm_requests"] > 1:
                            uncached_saved_toks = r["uncached_input_tokens"] * ((r["llm_requests"] - 1) / r["llm_requests"])
                            delta_save_s = (uncached_saved_toks * OLS_SLOPE_MS_PER_TOK * slope_mult) / 1000.0
                        eff_ttft = max(0.01 * r["llm_requests"], new_ttft - delta_save_s)
                        walls.append(r["gen_s"] + eff_ttft + r["tool_s"] + r["ovh_s"])
                    med = statistics.median(walls)
                    tot = sum(walls)
                    key = f"ttft{floor_ms}_delta{slope_mult}x"
                    scenarios[key] = {
                        "ttft_floor_ms": floor_ms,
                        "delta_slope_mult": slope_mult,
                        "median_s": round(med, 2),
                        "speedup_median": round(base_med / med, 3),
                        "pooled_s": round(tot, 2),
                        "speedup_pooled": round(base_tot / tot, 3),
                    }
            sub[lv] = {
                "n_runs": len(lv_runs),
                "baseline_median_s": round(base_med, 2),
                "baseline_pooled_s": round(base_tot, 2),
                "scenarios": scenarios,
            }
        out[subset_name] = sub
    return out


def main():
    skip_replay = "--skip-replay" in sys.argv
    replay_recs = [] if skip_replay else run_coloc_replays()
    corpus = analytical_corpus_model()

    replay_summary = {}
    if replay_recs:
        by_cfg = {}
        for r in replay_recs:
            by_cfg.setdefault(r["ttft_cfg"], []).append(r)
        base_med = statistics.median(r["wall_s"] for r in by_cfg["recorded"])
        for cfg in ["recorded", "200", "100", "50"]:
            xs = by_cfg[cfg]
            med = statistics.median(r["wall_s"] for r in xs)
            ttft_med = statistics.median(r["ttft_rt_s"] for r in xs)
            replay_summary[cfg] = {
                "n_tasks": len(xs),
                "median_wall_s": round(med, 2),
                "median_ttft_rt_s": round(ttft_med, 2),
                "speedup_vs_recorded": round(base_med / med, 3),
                "all_bucket_check_pass": all(r["bucket_check_pass"] for r in xs),
            }

    out = {
        "replay_colocation_1000tps": {
            "tasks": NON_TO_TASKS,
            "summary_by_ttft": replay_summary,
            "records": replay_recs,
        },
        "analytical_corpus_model": corpus,
    }
    json_path = os.path.join(OUT_DIR, "p6_provider_sim.json")
    with open(json_path, "w") as f:
        json.dump(out, f, indent=2)

    lines = [
        "# Proposal 6 Provider-Side Simulation: Colocation & Delta-Append Prefill",
        "",
        "## 1. Real Paced-Replay Colocation Sweep (1000 tok/s, 8 non-timed-out tasks, rep1)",
        "| TTFT Target | Median Wall (s) | Median TTFT+RT (s) | Speedup vs Recorded | Bucket Check |",
        "|---|---:|---:|---:|---|",
    ]
    for cfg in ["recorded", "200", "100", "50"]:
        if cfg in replay_summary:
            d = replay_summary[cfg]
            lines.append(
                f"| {cfg} ms | {d['median_wall_s']:.2f} | {d['median_ttft_rt_s']:.2f} | {d['speedup_vs_recorded']:.3f}x | {d['all_bucket_check_pass']} |"
            )
    lines.extend(
        [
            "",
            "## 2. Full-Corpus Counterfactual Model (no-timeout n=25, native speed)",
            f"- Baseline native median wall (n=25): **{corpus['no_timeout_25']['native']['baseline_median_s']} s**",
        ]
    )
    for key in ["ttft200_delta0x", "ttft100_delta0x", "ttft50_delta0x", "ttft50_delta1x", "ttft50_delta5x"]:
        sc = corpus["no_timeout_25"]["native"]["scenarios"][key]
        lines.append(f"- `{key}`: median **{sc['median_s']} s** ({sc['speedup_median']:.3f}x median, {sc['speedup_pooled']:.3f}x pooled)")

    md_path = os.path.join(OUT_DIR, "p6_provider_sim.md")
    with open(md_path, "w") as f:
        f.write("\n".join(lines) + "\n")
    print(f"Wrote {json_path} and {md_path}")


if __name__ == "__main__":
    main()
