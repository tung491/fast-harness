#!/usr/bin/env python3
"""Generate 300-DPI PDF + PNG figures for the 7 optimization proposals under figures/proposals/."""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import common_style as cs
import matplotlib.pyplot as plt
import numpy as np

ROOT = str(cs.ROOT)
RES_JSON = os.path.join(ROOT, "results", "proposals_final", "proposals_results.json")
OUT_DIR = os.path.join(ROOT, "figures", "proposals")
os.makedirs(OUT_DIR, exist_ok=True)


def save_fig(fig, stem):
    for ext in ("pdf", "png"):
        p = os.path.join(OUT_DIR, f"{stem}.{ext}")
        fig.savefig(p, dpi=300, bbox_inches="tight")
    plt.close(fig)


def plot_speedup(arms):
    order = [a for a in ["fix", "opt1_codemode", "opt2_nonblocking", "opt3_warm", "opt4_speculate", "opt6_protocol", "opt7_compact", "opt_all"] if a in arms]
    if not order:
        return
    short = {
        "fix": "Fix (passive codemode)",
        "opt1_codemode": "P1: Forced Codemode",
        "opt2_nonblocking": "P2: Non-blocking Tools",
        "opt3_warm": "P3: Warm Daemon + Index",
        "opt4_speculate": "P4: Speculate + Prefetch",
        "opt6_protocol": "P6: KeepAlive + RPC",
        "opt7_compact": "P7: Compact + Handles",
        "opt_all": "Combined (All)",
    }
    fig, ax = plt.subplots(figsize=(6.8, 3.8))
    y = np.arange(len(order))
    for i, a in enumerate(order):
        pa = arms[a].get("paired_all") or {}
        pn = arms[a].get("paired_noto") or {}
        if pa.get("speedup_hl") is not None:
            est, lo, hi = pa["speedup_hl"], pa["speedup_ci_lo"], pa["speedup_ci_hi"]
            ax.errorbar(est, i - 0.14, xerr=[[est - lo], [hi - est]], fmt="o", color="#1f77b4", capsize=3, markersize=5, label="All valid pairs" if i == 0 else None)
        if pn.get("speedup_hl") is not None:
            est, lo, hi = pn["speedup_hl"], pn["speedup_ci_lo"], pn["speedup_ci_hi"]
            ax.errorbar(est, i + 0.14, xerr=[[est - lo], [hi - est]], fmt="s", color="#ff7f0e", capsize=3, markersize=4.5, label="Non-timed-out pairs" if i == 0 else None)
    ax.axvline(1.0, color="gray", linestyle="--", linewidth=1)
    ax.set_yticks(y)
    ax.set_yticklabels([f"{short.get(a, a)} (n={arms[a]['n_valid']})" for a in order])
    ax.set_ylim(len(order) - 0.45, -0.55)
    ax.set_xlabel("Paired Speedup vs. Baseline (Baseline / Arm, HL 95% CI)")
    ax.set_title("End-to-End Speedup Across Optimization Proposals (Native ~1750 tok/s)")
    ax.grid(axis="x", alpha=0.3)
    ax.legend(loc="lower right", frameon=True, fontsize=8)
    save_fig(fig, "fig_proposals_speedup")


def plot_buckets(arms):
    order = [a for a in ["baseline", "fix", "opt1_codemode", "opt2_nonblocking", "opt3_warm", "opt4_speculate", "opt6_protocol", "opt7_compact", "opt_all"] if a in arms]
    if not order:
        return
    short = {
        "baseline": "Baseline", "fix": "Fix", "opt1_codemode": "P1", "opt2_nonblocking": "P2",
        "opt3_warm": "P3", "opt4_speculate": "P4", "opt6_protocol": "P6", "opt7_compact": "P7", "opt_all": "All",
    }
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(8.2, 3.6), sharey=True)
    x = np.arange(len(order))
    b_keys = ["generation", "ttft_roundtrip", "tool_execution", "harness_overhead"]
    b_labs = ["Generation", "TTFT + RTT", "Tool Execution", "Harness Ovh"]
    b_cols = [cs.COLORS[k] for k in b_keys]

    for ax, stat_key, title in [
        (ax1, "median_per_turn_share", "Median Per-Turn Share (%)"),
        (ax2, "pooled_share_noto", "Pooled Non-Timed-Out Share (%)"),
    ]:
        bottom = np.zeros(len(order))
        for k, lab, col in zip(b_keys, b_labs, b_cols):
            vals = []
            for a in order:
                if stat_key == "median_per_turn_share":
                    vals.append((arms[a][stat_key][k]["median"] or 0) * 100.0)
                else:
                    vals.append((arms[a][stat_key][k] or 0) * 100.0)
            vals = np.array(vals)
            ax.bar(x, vals, bottom=bottom, color=col, width=0.65, label=lab if ax is ax1 else None)
            bottom += vals
        ax.set_xticks(x)
        ax.set_xticklabels([short.get(a, a) for a in order], rotation=30, ha="right", fontsize=8)
        ax.set_title(title)
        ax.set_ylim(0, 105)
        ax.grid(axis="y", alpha=0.3)
    ax1.set_ylabel("Share of Turn / Active Wall (%)")
    ax1.legend(loc="upper center", bbox_to_anchor=(1.08, -0.22), ncol=4, frameon=True, fontsize=8)
    save_fig(fig, "fig_proposals_buckets")


def plot_mechanisms(arms):
    order = [a for a in ["baseline", "fix", "opt1_codemode", "opt2_nonblocking", "opt3_warm", "opt4_speculate", "opt6_protocol", "opt7_compact", "opt_all"] if a in arms]
    if not order:
        return
    short = {
        "baseline": "Base", "fix": "Fix", "opt1_codemode": "P1", "opt2_nonblocking": "P2",
        "opt3_warm": "P3", "opt4_speculate": "P4", "opt6_protocol": "P6", "opt7_compact": "P7", "opt_all": "All",
    }
    x = np.arange(len(order))
    fig, axs = plt.subplots(2, 2, figsize=(8.2, 5.4))

    reqs = [arms[a]["totals"]["llm_requests"] / max(1, arms[a]["n_valid"]) for a in order]
    axs[0, 0].bar(x, reqs, color="#2ca02c")
    axs[0, 0].set_title("Mean LLM Requests / Run")
    axs[0, 0].set_xticks(x); axs[0, 0].set_xticklabels([short[a] for a in order], fontsize=8)

    tdurs = [arms[a]["mechanisms"]["tool_dur_ms_median"] or 0 for a in order]
    axs[0, 1].bar(x, tdurs, color="#d62728")
    axs[0, 1].set_title("Median Tool Call Duration (ms)")
    axs[0, 1].set_xticks(x); axs[0, 1].set_xticklabels([short[a] for a in order], fontsize=8)

    intoks = [arms[a]["totals"]["input_tokens"] / max(1, arms[a]["totals"]["llm_requests"]) for a in order]
    axs[1, 0].bar(x, intoks, color="#9467bd")
    axs[1, 0].set_title("Mean Uncached Input Tokens / Request")
    axs[1, 0].set_xticks(x); axs[1, 0].set_xticklabels([short[a] for a in order], fontsize=8)

    passes = [arms[a]["pass_rate"] * 100.0 for a in order]
    axs[1, 1].bar(x, passes, color="#1f77b4")
    axs[1, 1].set_title("Task Pass Rate (%)")
    axs[1, 1].set_ylim(0, 100)
    axs[1, 1].set_xticks(x); axs[1, 1].set_xticklabels([short[a] for a in order], fontsize=8)

    for ax in axs.flat:
        ax.grid(axis="y", alpha=0.3)
    fig.tight_layout()
    save_fig(fig, "fig_proposals_mechanisms")


def plot_simulations(sims):
    p5 = sims.get("p5_undo_after")
    p6 = sims.get("p6_provider_sim")
    if not p5 or not p6:
        return
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(8.2, 3.5))

    levels = ["30", "100", "300", "1000", "native"]
    for d, col in [(1, "#1f77b4"), (2, "#2ca02c"), (5, "#ff7f0e"), (10, "#d62728"), (15, "#9467bd")]:
        ys = []
        for lv in levels:
            row = next(x for x in p5["sweep"]["no_timeout_25"][lv]["delays"] if x["delay_s"] == d)
            ys.append(row["speedup_median_per_call"])
        ax1.plot(levels, ys, marker="o", color=col, label=f"d={d}s")
    ax1.set_title("P5: Undo-After Speedup vs. Ask-Before (n=25)")
    ax1.set_xlabel("Decode Speed (tok/s)")
    ax1.set_ylabel("Median Speedup (Ask / Undo)")
    ax1.grid(alpha=0.3)
    ax1.legend(fontsize=7.5, frameon=True)

    rep_sum = p6.get("replay_colocation_1000tps", {}).get("summary_by_ttft", {})
    if rep_sum:
        cfgs = [c for c in ["recorded", "200", "100", "50"] if c in rep_sum]
        walls = [rep_sum[c]["median_wall_s"] for c in cfgs]
        ttfts = [rep_sum[c]["median_ttft_rt_s"] for c in cfgs]
        other = [w - t for w, t in zip(walls, ttfts)]
        xc = np.arange(len(cfgs))
        ax2.bar(xc, ttfts, color="#2ca02c", label="TTFT + RTT")
        ax2.bar(xc, other, bottom=ttfts, color="#7f7f7f", label="Gen + Tool + Ovh")
        ax2.set_xticks(xc)
        ax2.set_xticklabels([f"{c}\n({'live' if c=='recorded' else 'ms'})" for c in cfgs], fontsize=8)
        ax2.set_title("P6: Colocated TTFT Replay @ 1000 tok/s (n=8)")
        ax2.set_ylabel("Median Run Wall (s)")
        ax2.grid(axis="y", alpha=0.3)
        ax2.legend(fontsize=7.5, frameon=True)

    fig.tight_layout()
    save_fig(fig, "fig_proposals_simulations")


def main():
    cs.apply_style() if hasattr(cs, "apply_style") else None
    data = json.load(open(RES_JSON))
    plot_speedup(data["arms"])
    plot_buckets(data["arms"])
    plot_mechanisms(data["arms"])
    plot_simulations(data["simulations"])
    print(f"Wrote figures to {OUT_DIR}")


if __name__ == "__main__":
    main()
