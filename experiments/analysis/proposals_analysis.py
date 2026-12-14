#!/usr/bin/env python3
"""Multi-arm statistical analysis across baseline, fix, and the 7 optimization proposals.

Read-only over:
  - results/{arm}_live/status.json + experiments/runs/{arm}_live/<task>/rep<k>/
  - results/proposals_sim/{p5_undo_after.json, p6_provider_sim.json}
Reuses exact statistical functions from experiments/analysis/full_analysis.py.

Outputs (results/proposals_final/):
  - proposals_results.json
  - arm_summary.csv
  - mechanism_metrics.csv
  - per_task_matrix.csv
  - proposals_report.md
"""
import csv
import importlib.util
import json
import math
import os
import statistics
import sys

sys.dont_write_bytecode = True
ROOT = "/Users/tung491/orca/projects/fast_harness"
OUT_DIR = os.path.join(ROOT, "results", "proposals_final")
os.makedirs(OUT_DIR, exist_ok=True)

_fa_spec = importlib.util.spec_from_file_location(
    "fh_full_analysis",
    os.path.join(ROOT, "experiments", "analysis", "full_analysis.py"),
)
FA = importlib.util.module_from_spec(_fa_spec)
_fa_spec.loader.exec_module(FA)

ARMS = [
    "baseline",
    "fix",
    "opt1_codemode",
    "opt2_nonblocking",
    "opt3_warm",
    "opt4_speculate",
    "opt6_protocol",
    "opt7_compact",
    "opt_all",
]
ARM_LABELS = {
    "baseline": "Baseline (unmodified pi)",
    "fix": "Fix (passive codemode)",
    "opt1_codemode": "P1: Forced Codemode (mode=only)",
    "opt2_nonblocking": "P2: Non-blocking Tools",
    "opt3_warm": "P3: Warm Daemon + Index",
    "opt4_speculate": "P4: Streaming Speculate + Prefetch",
    "opt6_protocol": "P6: Protocol KeepAlive + RPC",
    "opt7_compact": "P7: Compact Outputs + Handles",
    "opt_all": "Combined (P1+P2+P3+P4+P6+P7)",
}
BUCKETS = ("generation", "ttft_roundtrip", "tool_execution", "harness_overhead")


def jl(p):
    return FA.jl(p)


def _jl_no_prewarm(p):
    rows = _orig_fa_jl(p)
    if p.endswith("proxy.jsonl"):
        return [x for x in rows if x.get("mode") != "prewarm"]
    return rows


_orig_fa_jl = FA.jl
FA.jl = _jl_no_prewarm


def _rj_fix(p):
    d = _orig_fa_rj(p)
    if d and p.endswith("summary_buckets.json") and d.get("agent_span_ms") is None:
        s = _orig_fa_rj(p.replace("summary_buckets.json", "summary.json")) or {}
        d["agent_span_ms"] = (s.get("wall_s_pi_process") or 0) * 1000.0
    return d


_orig_fa_rj = FA.rj
FA.rj = _rj_fix


def rj(p):
    return FA.rj(p)


def load_arm_runs(arm):
    status_path = os.path.join(ROOT, "results", f"{arm}_live", "status.json")
    st = rj(status_path)
    if not st:
        return [], []
    runs = []
    turns = []
    for key, entry in st.get("runs", {}).items():
        if entry.get("state") != "valid":
            continue
        task, rep = key.split("/")
        d = entry["run_dir"]
        if not os.path.exists(os.path.join(d, "exit_code")):
            continue
        row, pt = FA.load_run(arm, "native", task, rep, d, entry, None)
        # Mechanism logs
        px = _orig_fa_jl(os.path.join(d, "proxy.jsonl"))
        chat_px = [x for x in px if x.get("mode") == "record" and "n" in x]
        row["conn_reused_count"] = sum(1 for x in chat_px if x.get("conn_reused") is True)
        row["conn_total_checked"] = sum(1 for x in chat_px if "conn_reused" in x)
        al = jl(os.path.join(d, "async_jobs.jsonl"))
        row["async_detached"] = sum(1 for x in al if x.get("event") in ("detached", "started_async"))
        row["async_overlap_ms"] = sum(float(x.get("detach_to_end_ms") or 0) for x in al if x.get("event") == "finished" and x.get("detached"))
        wl = jl(os.path.join(d, "warm_stats.jsonl"))
        row["warm_read_hits"] = sum(1 for x in wl if x.get("op") == "read_file" and x.get("cache_hit") is True)
        row["warm_read_total"] = sum(1 for x in wl if x.get("op") == "read_file")
        row["warm_search_calls"] = sum(1 for x in wl if x.get("op") == "warm_search")
        sl = jl(os.path.join(d, "speculate_stats.jsonl"))
        row["spec_hits"] = sum(1 for x in sl if x.get("event") in ("spec_hit_read", "spec_hit_bash", "prefetch_hit_read"))
        row["spec_launches"] = sum(1 for x in sl if x.get("event") in ("spec_launch_read", "spec_launch_bash", "prefetch_launch"))
        row["spec_overlap_ms"] = sum(float(x.get("overlapped_ms") or 0) for x in sl if "overlapped_ms" in x)
        cl = jl(os.path.join(d, "compact_stats.jsonl"))
        row["compact_events"] = sum(1 for x in cl if x.get("event") == "compacted")
        row["compact_chars_saved"] = sum(int(x.get("chars_saved") or 0) for x in cl if x.get("event") == "compacted")
        row["read_output_calls"] = sum(1 for x in cl if x.get("event") == "read_output")
        row["n_container_execs"] = (rj(os.path.join(d, "summary.json")) or {}).get("n_container_execs", 0)
        # Median tool call duration from timing.jsonl
        ev = jl(os.path.join(d, "timing.jsonl"))
        t_durs = [float(e["durationMs"]) for e in ev if e.get("type") == "tool_execution_end" and e.get("durationMs") is not None]
        row["tool_durs_ms"] = t_durs
        runs.append(row)
        turns.extend(pt)
    return runs, turns


def summarize_arm(arm, runs, turns, base_by_key):
    if not runs:
        return None
    n = len(runs)
    n_to = sum(1 for r in runs if r["agent_timed_out"])
    n_pass = sum(1 for r in runs if r["task_pass"])
    walls = [r["wall_s"] for r in runs]
    no_to_runs = [r for r in runs if not r["agent_timed_out"]]
    walls_noto = [r["wall_s"] for r in no_to_runs]

    # Paired comparisons vs baseline (by task_id, rep)
    pairs = []
    pairs_noto = []
    for r in runs:
        b = base_by_key.get((r["task_id"], r["rep"]))
        if b:
            pairs.append((b, r))
            if not b["agent_timed_out"] and not r["agent_timed_out"]:
                pairs_noto.append((b, r))

    def pair_stats(plist):
        if not plist:
            return {}
        diffs = [f["wall_s"] - b["wall_s"] for b, f in plist]
        lrs = [math.log(b["wall_s"] / f["wall_s"]) for b, f in plist if b["wall_s"] > 0 and f["wall_s"] > 0]
        hl_diff = FA.hodges_lehmann(diffs)
        w_diff = FA.wilcoxon_exact(diffs)
        hl_lr = FA.hodges_lehmann(lrs)
        b_pass_f_fail = sum(1 for b, f in plist if b["task_pass"] and not f["task_pass"])
        b_fail_f_pass = sum(1 for b, f in plist if not b["task_pass"] and f["task_pass"])
        return {
            "n_pairs": len(plist),
            "hl_diff_s": hl_diff.get("est"),
            "hl_diff_ci_lo": hl_diff.get("lo"),
            "hl_diff_ci_hi": hl_diff.get("hi"),
            "wilcoxon_p": w_diff.get("p"),
            "speedup_hl": math.exp(hl_lr["est"]) if hl_lr.get("est") is not None else None,
            "speedup_ci_lo": math.exp(hl_lr["lo"]) if hl_lr.get("lo") is not None else None,
            "speedup_ci_hi": math.exp(hl_lr["hi"]) if hl_lr.get("hi") is not None else None,
            "mcnemar_b_only": b_pass_f_fail,
            "mcnemar_f_only": b_fail_f_pass,
            "mcnemar_p": FA.mcnemar_exact(b_pass_f_fail, b_fail_f_pass),
        }

    # Median per-turn bucket shares
    med_shares = {}
    for b in BUCKETS + ("nongen",):
        d = FA.dist([t[f"share_{b}"] for t in turns])
        med_shares[b] = d

    # Pooled bucket shares (all & non-timed-out)
    def pooled(rlist):
        tot = {b: sum(r[f"{b}_s"] for r in rlist) for b in BUCKETS}
        s = sum(tot.values())
        return {b: (tot[b] / s if s > 0 else None) for b in BUCKETS} | {
            "nongen": ((s - tot["generation"]) / s if s > 0 else None),
            "total_bucket_s": s,
        }

    all_tool_durs = [d for r in runs for d in r["tool_durs_ms"]]
    all_ttfts = [r["proxy_ttft_ms_median"] for r in runs if r.get("proxy_ttft_ms_median") is not None]
    out_tok_ok = sum(r["output_tokens_ok_turns"] for r in runs)
    gen_s_tot = sum(r["generation_s"] for r in runs)

    return {
        "arm": arm,
        "label": ARM_LABELS.get(arm, arm),
        "n_valid": n,
        "n_timed_out": n_to,
        "n_pass": n_pass,
        "pass_rate": n_pass / n if n else 0,
        "wall_dist_all": FA.dist(walls),
        "wall_dist_noto": FA.dist(walls_noto),
        "paired_all": pair_stats(pairs) if arm != "baseline" else None,
        "paired_noto": pair_stats(pairs_noto) if arm != "baseline" else None,
        "median_per_turn_share": med_shares,
        "pooled_share_all": pooled(runs),
        "pooled_share_noto": pooled(no_to_runs),
        "totals": {
            "turns": sum(r["turns"] for r in runs),
            "llm_requests": sum(r["llm_requests"] for r in runs),
            "tool_calls_top": sum(r["tool_calls_top_level"] for r in runs),
            "codemode_calls": sum(r["codemode_calls"] for r in runs),
            "nested_tool_calls": sum(r["nested_tool_calls"] for r in runs),
            "input_tokens": sum(r["input_tokens"] for r in runs),
            "cache_read_tokens": sum(r["cache_read_tokens"] for r in runs),
            "output_tokens": sum(r["output_tokens"] for r in runs),
            "spend_usd": round(sum(r.get("spend_usd") or r.get("pi_cost_usd_from_usage") or 0 for r in runs), 4),
            "pooled_gen_tok_s": round(out_tok_ok / gen_s_tot, 1) if gen_s_tot > 0 else None,
        },
        "mechanisms": {
            "n_container_execs_total": sum(r["n_container_execs"] for r in runs),
            "tool_dur_ms_median": round(statistics.median(all_tool_durs), 2) if all_tool_durs else None,
            "proxy_ttft_ms_median": round(statistics.median(all_ttfts), 2) if all_ttfts else None,
            "conn_reused_count": sum(r["conn_reused_count"] for r in runs),
            "conn_total_checked": sum(r["conn_total_checked"] for r in runs),
            "async_detached_total": sum(r["async_detached"] for r in runs),
            "async_overlap_s_total": round(sum(r["async_overlap_ms"] for r in runs) / 1000.0, 3),
            "warm_read_hits": sum(r["warm_read_hits"] for r in runs),
            "warm_read_total": sum(r["warm_read_total"] for r in runs),
            "warm_search_calls": sum(r["warm_search_calls"] for r in runs),
            "spec_hits": sum(r["spec_hits"] for r in runs),
            "spec_launches": sum(r["spec_launches"] for r in runs),
            "spec_overlap_s_total": round(sum(r["spec_overlap_ms"] for r in runs) / 1000.0, 3),
            "compact_events": sum(r["compact_events"] for r in runs),
            "compact_chars_saved": sum(r["compact_chars_saved"] for r in runs),
            "read_output_calls": sum(r["read_output_calls"] for r in runs),
            "bucket_check_all_pass": all(r["bucket_check_pass_file"] and r["bucket_neg_count"] == 0 and r["bucket_max_sum_err_ms"] <= 1.0 for r in runs),
            "cerebras_pin_all_ok": all(r.get("served_by_cerebras_only") for r in runs),
        },
    }


def main():
    all_runs = {}
    all_turns = {}
    for arm in ARMS:
        runs, turns = load_arm_runs(arm)
        if runs:
            all_runs[arm] = runs
            all_turns[arm] = turns

    base_by_key = {(r["task_id"], r["rep"]): r for r in all_runs.get("baseline", [])}
    summaries = {}
    for arm in ARMS:
        if arm in all_runs:
            summaries[arm] = summarize_arm(arm, all_runs[arm], all_turns[arm], base_by_key)

    # Balanced rep1 subset (10/10 tasks complete across all 9 arms)
    rep1_by_key = {(r["task_id"], r["rep"]): r for r in all_runs.get("baseline", []) if r["rep"] == "rep1"}
    rep1_summaries = {}
    for arm in ARMS:
        r1_runs = [r for r in all_runs.get(arm, []) if r["rep"] == "rep1"]
        r1_turns = [t for t in all_turns.get(arm, []) if t["rep"] == "rep1"]
        if r1_runs:
            rep1_summaries[arm] = summarize_arm(arm, r1_runs, r1_turns, rep1_by_key)

    p5_sim = rj(os.path.join(ROOT, "results", "proposals_sim", "p5_undo_after.json"))
    p6_sim = rj(os.path.join(ROOT, "results", "proposals_sim", "p6_provider_sim.json"))

    out = {
        "arms": summaries,
        "arms_rep1_balanced": rep1_summaries,
        "simulations": {"p5_undo_after": p5_sim, "p6_provider_sim": p6_sim},
    }
    json_path = os.path.join(OUT_DIR, "proposals_results.json")
    with open(json_path, "w") as f:
        json.dump(out, f, indent=2)

    # Write arm_summary.csv
    arm_csv = os.path.join(OUT_DIR, "arm_summary.csv")
    with open(arm_csv, "w", newline="") as f:
        cols = [
            "arm", "label", "n_valid", "n_timed_out", "n_pass", "pass_rate",
            "wall_median_s", "wall_iqr_s", "wall_noto_median_s",
            "hl_diff_s", "hl_diff_ci_lo", "hl_diff_ci_hi", "wilcoxon_p",
            "speedup_hl", "speedup_ci_lo", "speedup_ci_hi", "mcnemar_p",
            "med_share_gen", "med_share_ttft_rt", "med_share_tool", "med_share_ovh", "med_share_nongen",
            "pooled_noto_gen", "pooled_noto_ttft_rt", "pooled_noto_tool",
            "llm_requests", "input_tokens", "output_tokens", "spend_usd", "pooled_gen_tok_s",
        ]
        w = csv.DictWriter(f, fieldnames=cols)
        w.writeheader()
        for arm in ARMS:
            s = summaries.get(arm)
            if not s:
                continue
            pa = s.get("paired_all") or {}
            ms = s["median_per_turn_share"]
            pn = s["pooled_share_noto"]
            w.writerow({
                "arm": arm,
                "label": s["label"],
                "n_valid": s["n_valid"],
                "n_timed_out": s["n_timed_out"],
                "n_pass": s["n_pass"],
                "pass_rate": round(s["pass_rate"], 4),
                "wall_median_s": round(s["wall_dist_all"]["median"], 3),
                "wall_iqr_s": round(s["wall_dist_all"]["iqr"], 3),
                "wall_noto_median_s": round(s["wall_dist_noto"]["median"], 3) if s["wall_dist_noto"].get("n") else "",
                "hl_diff_s": round(pa["hl_diff_s"], 3) if pa.get("hl_diff_s") is not None else "",
                "hl_diff_ci_lo": round(pa["hl_diff_ci_lo"], 3) if pa.get("hl_diff_ci_lo") is not None else "",
                "hl_diff_ci_hi": round(pa["hl_diff_ci_hi"], 3) if pa.get("hl_diff_ci_hi") is not None else "",
                "wilcoxon_p": round(pa["wilcoxon_p"], 4) if pa.get("wilcoxon_p") is not None else "",
                "speedup_hl": round(pa["speedup_hl"], 4) if pa.get("speedup_hl") is not None else "",
                "speedup_ci_lo": round(pa["speedup_ci_lo"], 4) if pa.get("speedup_ci_lo") is not None else "",
                "speedup_ci_hi": round(pa["speedup_ci_hi"], 4) if pa.get("speedup_ci_hi") is not None else "",
                "mcnemar_p": round(pa["mcnemar_p"], 4) if pa.get("mcnemar_p") is not None else "",
                "med_share_gen": round(ms["generation"]["median"], 4),
                "med_share_ttft_rt": round(ms["ttft_roundtrip"]["median"], 4),
                "med_share_tool": round(ms["tool_execution"]["median"], 4),
                "med_share_ovh": round(ms["harness_overhead"]["median"], 4),
                "med_share_nongen": round(ms["nongen"]["median"], 4),
                "pooled_noto_gen": round(pn["generation"], 4) if pn.get("generation") is not None else "",
                "pooled_noto_ttft_rt": round(pn["ttft_roundtrip"], 4) if pn.get("ttft_roundtrip") is not None else "",
                "pooled_noto_tool": round(pn["tool_execution"], 4) if pn.get("tool_execution") is not None else "",
                "llm_requests": s["totals"]["llm_requests"],
                "input_tokens": s["totals"]["input_tokens"],
                "output_tokens": s["totals"]["output_tokens"],
                "spend_usd": s["totals"]["spend_usd"],
                "pooled_gen_tok_s": s["totals"]["pooled_gen_tok_s"],
            })

    # Write mechanism_metrics.csv
    mech_csv = os.path.join(OUT_DIR, "mechanism_metrics.csv")
    with open(mech_csv, "w", newline="") as f:
        mcols = ["arm", "codemode_calls", "nested_tool_calls"] + list(next(iter(summaries.values()))["mechanisms"].keys())
        w = csv.DictWriter(f, fieldnames=mcols)
        w.writeheader()
        for arm in ARMS:
            s = summaries.get(arm)
            if not s:
                continue
            w.writerow({
                "arm": arm,
                "codemode_calls": s["totals"]["codemode_calls"],
                "nested_tool_calls": s["totals"]["nested_tool_calls"],
                **s["mechanisms"],
            })

    # Write per_task_matrix.csv
    task_csv = os.path.join(OUT_DIR, "per_task_matrix.csv")
    tasks = sorted({r["task_id"] for rs in all_runs.values() for r in rs})
    with open(task_csv, "w", newline="") as f:
        tcols = ["task_id", "arm", "n_runs", "n_pass", "n_timed_out", "median_wall_s", "median_reqs", "median_turns"]
        w = csv.DictWriter(f, fieldnames=tcols)
        w.writeheader()
        for t in tasks:
            for arm in ARMS:
                rs = [r for r in all_runs.get(arm, []) if r["task_id"] == t]
                if not rs:
                    continue
                w.writerow({
                    "task_id": t,
                    "arm": arm,
                    "n_runs": len(rs),
                    "n_pass": sum(1 for r in rs if r["task_pass"]),
                    "n_timed_out": sum(1 for r in rs if r["agent_timed_out"]),
                    "median_wall_s": round(statistics.median(r["wall_s"] for r in rs), 3),
                    "median_reqs": statistics.median(r["llm_requests"] for r in rs),
                    "median_turns": statistics.median(r["turns"] for r in rs),
                })

    # Write proposals_report.md
    lines = [
        "# FastHarness Optimization Proposals Evaluation Report",
        "",
        "## 1. Live Experimental Comparison (Native Cerebras via OpenRouter, ~1750 tok/s)",
        "| Arm | n | Pass | Timed Out | Median Wall (s) | HL Diff vs Base (s) [95% CI] | Speedup (Base/Arm) [95% CI] | Median TTFT+RT% | Median Tool% | Requests |",
        "|---|---:|---:|---:|---:|---|---|---:|---:|---:|",
    ]
    for arm in ARMS:
        s = summaries.get(arm)
        if not s:
            continue
        pa = s.get("paired_all")
        diff_str = f"{pa['hl_diff_s']:+.2f} [{pa['hl_diff_ci_lo']:+.2f}, {pa['hl_diff_ci_hi']:+.2f}]" if pa and pa.get("hl_diff_s") is not None else "—"
        sp_str = f"{pa['speedup_hl']:.3f}x [{pa['speedup_ci_lo']:.3f}, {pa['speedup_ci_hi']:.3f}]" if pa and pa.get("speedup_hl") is not None else "—"
        ms = s["median_per_turn_share"]
        lines.append(
            f"| `{arm}` | {s['n_valid']} | {s['n_pass']}/{s['n_valid']} | {s['n_timed_out']} | "
            f"{s['wall_dist_all']['median']:.2f} | {diff_str} | {sp_str} | "
            f"{ms['ttft_roundtrip']['median']*100:.1f}% | {ms['tool_execution']['median']*100:.1f}% | {s['totals']['llm_requests']} |"
        )
    lines.extend([
        "",
        "## 1b. Balanced `rep1` Comparison (All 10 Frozen Tasks Complete in Every Arm, n=10)",
        "| Arm | n | Pass | Timed Out | Median Wall (s) | HL Diff vs Base (s) [95% CI] | Speedup (Base/Arm) [95% CI] | Requests |",
        "|---|---:|---:|---:|---:|---|---|---:|",
    ])
    for arm in ARMS:
        s1 = rep1_summaries.get(arm)
        if not s1:
            continue
        pa = s1.get("paired_all")
        diff_str = f"{pa['hl_diff_s']:+.2f} [{pa['hl_diff_ci_lo']:+.2f}, {pa['hl_diff_ci_hi']:+.2f}]" if pa and pa.get("hl_diff_s") is not None else "—"
        sp_str = f"{pa['speedup_hl']:.3f}x [{pa['speedup_ci_lo']:.3f}, {pa['speedup_ci_hi']:.3f}]" if pa and pa.get("speedup_hl") is not None else "—"
        lines.append(
            f"| `{arm}` | {s1['n_valid']} | {s1['n_pass']}/{s1['n_valid']} | {s1['n_timed_out']} | "
            f"{s1['wall_dist_all']['median']:.2f} | {diff_str} | {sp_str} | {s1['totals']['llm_requests']} |"
        )
    lines.extend(["", "## 2. Mechanism Diagnostics"])
    for arm in ARMS:
        s = summaries.get(arm)
        if not s:
            continue
        m = s["mechanisms"]
        lines.append(
            f"- **{arm}**: execs={m['n_container_execs_total']}, med_tool_ms={m['tool_dur_ms_median']}, "
            f"codemode={s['totals']['codemode_calls']}, async_detach={m['async_detached_total']} "
            f"(overlap={m['async_overlap_s_total']}s), warm_hits={m['warm_read_hits']}/{m['warm_read_total']}, "
            f"warm_search={m['warm_search_calls']}, spec_hits={m['spec_hits']} (overlap={m['spec_overlap_s_total']}s), "
            f"conn_reused={m['conn_reused_count']}/{m['conn_total_checked']}, "
            f"compacted={m['compact_events']} (saved {m['compact_chars_saved']} chars), "
            f"buckets_ok={m['bucket_check_all_pass']}, cerebras_ok={m['cerebras_pin_all_ok']}"
        )
    if p5_sim:
        b5 = p5_sim["benchmark"]
        lines.extend([
            "",
            "## 3. Offline Simulation: Proposal #5 (Ask-Before vs. Undo-After)",
            f"- Container workspace snapshot (`cp -al`): median **{b5['hardlink_snapshot']['median_ms']} ms**; rollback: **{b5['hardlink_rollback']['median_ms']} ms** (`docker commit`: **{b5['docker_commit']['median_ms']} ms**).",
            f"- Mutating calls in 30 baseline native runs: **{p5_sim['tool_call_classification']['mutating_calls']}/{p5_sim['tool_call_classification']['total_calls_baseline_native']}** ({p5_sim['tool_call_classification']['mutating_fraction']*100:.1f}%).",
            "- Undo-After speedup vs. Ask-Before (non-timed-out n=25, per-call delay): at 30 tok/s **1.02x–1.61x** (d=1–15s) vs. at native speed **1.27x–6.41x** (d=1–15s).",
        ])
    if p6_sim:
        rs = p6_sim.get("replay_colocation_1000tps", {}).get("summary_by_ttft", {})
        cm = p6_sim.get("analytical_corpus_model", {}).get("no_timeout_25", {}).get("native", {})
        lines.extend([
            "",
            "## 4. Offline & Replay Simulation: Proposal #6 (Provider Colocation & Delta-Append Prefill)",
            "- Real paced-replay colocation @ 1000 tok/s (n=8 non-timed-out tasks, rep1): " +
            ", ".join(f"{k} ms -> {rs[k]['median_wall_s']} s ({rs[k]['speedup_vs_recorded']}x)" for k in ("recorded", "200", "100", "50") if k in rs),
        ])
        if cm:
            sc50 = cm["scenarios"]["ttft50_delta0x"]
            sc50d = cm["scenarios"]["ttft50_delta1x"]
            lines.append(
                f"- Full-corpus native counterfactual (n=25): baseline median {cm['baseline_median_s']} s -> "
                f"50 ms TTFT **{sc50['median_s']} s ({sc50['speedup_median']}x)**, +delta-append 1x slope **{sc50d['median_s']} s ({sc50d['speedup_median']}x)**."
            )
    with open(os.path.join(OUT_DIR, "proposals_report.md"), "w") as f:
        lines.extend([
            "",
            "## 5. Scope, Partial Samples, Censoring & Execution Caveats",
            "- **Sample sizes (stopped at $20.00 OpenRouter account credit exhaustion, $19.82 used):** `baseline` (30), `fix` (30), `opt1_codemode` (30), `opt7_compact` (30), `opt3_warm` (30), `opt_all` (25), `opt2_nonblocking` (21), `opt6_protocol` (18), `opt4_speculate` (13). Because partial arms ran `tasks.json` in `rep1 -> rep2 -> rep3` order, see Section 1b for the balanced 10/10 task `rep1` comparison. To finish the remaining 43 runs after adding OpenRouter credit, run: `/bin/bash experiments/tb2/record_proposals.sh opt6_protocol opt4_speculate opt2_nonblocking opt_all`.",
            "- **Execution concurrency:** `baseline`, `fix`, `opt1_codemode`, `opt7_compact`, `opt3_warm`, and `opt6_protocol` (runs 1–12) executed serialized (one container at a time). Remaining runs of `opt6_protocol` (13–18), `opt4_speculate`, `opt2_nonblocking`, and `opt_all` ran concurrently (2–4 way on the 4-CPU / 8 GB Colima VM), which can introduce Rosetta CPU/I/O contention in `tool_execution` times compared to serialized runs.",
            "- **Emulation & right-censoring:** All TB2 containers target `linux/amd64` and run under Rosetta emulation on macOS `arm64`. Timed-out runs (`agent_timed_out=True`) are right-censored lower bounds on wall-clock and tool execution; both all-run and non-timed-out statistics are reported.",
        ])
        f.write("\n".join(lines) + "\n")
    print(f"Wrote proposals_results.json, arm_summary.csv, mechanism_metrics.csv, per_task_matrix.csv, proposals_report.md to {OUT_DIR}")


if __name__ == "__main__":
    main()
