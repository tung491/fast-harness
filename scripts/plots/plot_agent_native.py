#!/usr/bin/env python3
"""Generate Figures 7 and 8 for the 10-page paper_2027 extension under figures/proposals/."""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import common_style as cs
import matplotlib.pyplot as plt
import matplotlib.patches as mpatches
from matplotlib.patches import FancyBboxPatch, FancyArrowPatch
import numpy as np

ROOT = str(cs.ROOT)
BENCH_JSON = os.path.join(ROOT, "results", "proposals_sim", "agent_native_bench.json")
P5_JSON = os.path.join(ROOT, "results", "proposals_sim", "p5_undo_after.json")
OUT_DIR = os.path.join(ROOT, "figures", "proposals")
os.makedirs(OUT_DIR, exist_ok=True)


def save_fig(fig, stem):
    for ext in ("pdf", "png"):
        p = os.path.join(OUT_DIR, f"{stem}.{ext}")
        fig.savefig(p, dpi=300, bbox_inches="tight")
    plt.close(fig)


def plot_architecture():
    fig, ax = plt.subplots(figsize=(7.16, 3.35))
    ax.set_xlim(0, 100)
    ax.set_ylim(0, 100)
    ax.axis("off")

    # Column Headers
    ax.text(21.5, 95.5, "Legacy Human-Centric Stack", ha="center", va="center",
            fontsize=9.5, fontweight="bold", color="#7f1d1d")
    ax.text(78.0, 95.5, "Agent-Native OS & Software Stack", ha="center", va="center",
            fontsize=9.5, fontweight="bold", color="#1e3a8a")

    # Outer containers
    left_bg = FancyBboxPatch((1.0, 3.0), 41.0, 88.0, boxstyle="round,pad=0.8,rounding_size=2.0",
                             facecolor="#fef2f2", edgecolor="#fca5a5", linewidth=1.0, zorder=0)
    right_bg = FancyBboxPatch((57.0, 3.0), 42.0, 88.0, boxstyle="round,pad=0.8,rounding_size=2.0",
                              facecolor="#eff6ff", edgecolor="#93c5fd", linewidth=1.0, zorder=0)
    ax.add_patch(left_bg)
    ax.add_patch(right_bg)

    # Left Stack: 5 human-centric layers
    left_layers = [
        (74.5, 13.5, "Stateless WAN JSON Replay", "58.9% median TTFT+RTT share"),
        (57.5, 13.5, "Verbose ANSI & Prose Streams", "1.04M wasted chars (112 events)"),
        (40.5, 13.5, "Blocking Loops & Ask-Before", "1.27x-6.41x approval stalls"),
        (23.5, 13.5, "Fork-per-Command POSIX Shell", "908 execs; 194 ms med tool call"),
        (6.5,  13.5, "Single Mutable Rootfs", "745 ms commit; zero branching"),
    ]
    for y, h, title, sub in left_layers:
        box = FancyBboxPatch((3.0, y), 37.0, h, boxstyle="round,pad=0.4,rounding_size=1.4",
                             facecolor="#ffffff", edgecolor="#dc2626", linewidth=0.9, zorder=2)
        ax.add_patch(box)
        ax.text(21.5, y + h * 0.65, title, ha="center", va="center",
                fontsize=7.8, fontweight="bold", color="#991b1b", zorder=3)
        ax.text(21.5, y + h * 0.27, sub, ha="center", va="center",
                fontsize=6.8, color="#4b5563", zorder=3)

    # Downward/sequential bottleneck arrows on left
    for y_top in [74.5, 57.5, 40.5, 23.5]:
        ax.annotate("", xy=(21.5, y_top - 3.3), xytext=(21.5, y_top - 0.2),
                    arrowprops=dict(arrowstyle="->", color="#dc2626", lw=0.9))

    # Center Transition Arrow
    arr = FancyArrowPatch((43.5, 48.0), (55.5, 48.0), arrowstyle="Simple,tail_width=5,head_width=11,head_length=8",
                          facecolor="#1d4ed8", edgecolor="#1e3a8a", linewidth=0.8, zorder=4)
    ax.add_patch(arr)
    ax.text(49.5, 56.5, "Drop\nHuman-Only\nErgonomics", ha="center", va="center",
            fontsize=7.0, fontweight="bold", color="#1e3a8a")

    # Right Stack: Top 3 layers + Highlighted Tri-Property Sandbox
    right_top = [
        (75.5, 12.5, "L4: Colocated Delta-KV Transport", "50 ms TTFT + delta prefill (1.59x-1.71x)"),
        (60.0, 12.5, "L3: Typed RPC, Handles & Async Events", "-38% spend (P7); 0 TO (P2); -93% search bytes"),
        (44.5, 12.5, "L2: Persistent Worker & RAM Index", "62 ms tools (3.1x, P3); 47% read cache hits"),
    ]
    for y, h, title, sub in right_top:
        box = FancyBboxPatch((59.0, y), 38.0, h, boxstyle="round,pad=0.4,rounding_size=1.4",
                             facecolor="#ffffff", edgecolor="#2563eb", linewidth=0.9, zorder=2)
        ax.add_patch(box)
        ax.text(78.0, y + h * 0.65, title, ha="center", va="center",
                fontsize=7.6, fontweight="bold", color="#1e40af", zorder=3)
        ax.text(78.0, y + h * 0.26, sub, ha="center", va="center",
                fontsize=6.7, color="#374151", zorder=3)

    # Highlighted L1: Tri-Property Low-Cost Sandbox
    l1_box = FancyBboxPatch((59.0, 5.5), 38.0, 35.5, boxstyle="round,pad=0.4,rounding_size=1.6",
                            facecolor="#dbeafe", edgecolor="#1d4ed8", linewidth=1.4, zorder=2)
    ax.add_patch(l1_box)
    ax.text(78.0, 38.0, "L1: Tri-Property Low-Cost Sandbox", ha="center", va="center",
            fontsize=8.0, fontweight="bold", color="#1e3a8a", zorder=3)
    ax.text(78.0, 34.0, "CoW / Namespace Kernel Primitive", ha="center", va="center",
            fontsize=6.6, style="italic", color="#1e40af", zorder=3)

    # Inside L1: Branching schematic
    snap_box = FancyBboxPatch((60.8, 17.0), 8.4, 11.5, boxstyle="round,pad=0.2,rounding_size=1.0",
                              facecolor="#ffffff", edgecolor="#1d4ed8", linewidth=0.9, zorder=3)
    ax.add_patch(snap_box)
    ax.text(65.0, 24.8, "snap()", ha="center", va="center", fontsize=6.7, fontweight="bold", color="#1e3a8a", zorder=4)
    ax.text(65.0, 20.0, "0 KiB\ndata", ha="center", va="center", fontsize=5.8, color="#374151", zorder=4)

    # 3 branches B0, B1, Bk
    branch_specs = [
        (26.5, "B0 (winner)", "#dcfce7", "#15803d", "commit()"),
        (19.8, "B1 (loser)",  "#fee2e2", "#b91c1c", "rollback()"),
        (13.1, "Bk (abort)",  "#fee2e2", "#b91c1c", "drop()"),
    ]
    for by, blab, bfc, bec, action_lab in branch_specs:
        ax.annotate("", xy=(73.0, by + 2.3), xytext=(69.4, 22.8),
                    arrowprops=dict(arrowstyle="->", color="#1d4ed8", lw=0.8), zorder=3)
        bb = FancyBboxPatch((73.2, by), 10.4, 4.6, boxstyle="round,pad=0.15,rounding_size=0.8",
                            facecolor=bfc, edgecolor=bec, linewidth=0.8, zorder=3)
        ax.add_patch(bb)
        ax.text(78.4, by + 2.3, blab, ha="center", va="center", fontsize=6.1, fontweight="bold", color=bec, zorder=4)
        ax.annotate("", xy=(87.0, by + 2.3), xytext=(83.8, by + 2.3),
                    arrowprops=dict(arrowstyle="->", color=bec, lw=0.8), zorder=3)
        ax.text(91.5, by + 2.3, action_lab, ha="center", va="center", fontsize=6.2, fontweight="bold", color=bec, zorder=4)

    # Three property pills cleanly spaced inside L1 (x in [59.0, 97.0], width 38)
    pills = [
        (65.3, "1. Rollback\n(0.7-59 ms)"),
        (78.0, "2. Isolation\n(NS / seccomp)"),
        (90.7, "3. Parallel\nK-Branching"),
    ]
    for px, plab in pills:
        ax.text(px, 8.6, plab, ha="center", va="center", fontsize=5.7, fontweight="bold",
                color="#1e3a8a", bbox=dict(boxstyle="round,pad=0.22", facecolor="#ffffff", edgecolor="#60a5fa", lw=0.7),
                zorder=4)

    save_fig(fig, "fig_agent_native_arch")


def plot_benchmarks():
    with open(BENCH_JSON) as f:
        bench = json.load(f)
    with open(P5_JSON) as f:
        p5 = json.load(f)

    ba = bench["benchmark_a_sandbox"]
    bb = bench["benchmark_b_cli_vs_rpc"]
    ks = ba["k_values"]
    commit_ms = p5["benchmark"]["docker_commit"]["median_ms"]

    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(7.16, 2.75))

    # Panel A: K-way branching latency
    styles = [
        ("full_copy", "Full Copy (cp -R, +203 MiB @ K=16)", "#d62728", "o", "-"),
        ("hardlink_oslink", "Hardlink (os.link, 0 MiB data)", "#ff7f0e", "s", "--"),
        ("apfs_cow_clonefile", "APFS CoW (cp -cR, 0 KiB df delta)", "#1f77b4", "D", "-"),
    ]
    for key, label, col, mk, ls in styles:
        ys = [ba["substrates"][key][str(k)]["branch_create"]["median_ms"] for k in ks]
        ax1.plot(ks, ys, marker=mk, linestyle=ls, color=col, linewidth=1.6, markersize=5, label=label)

    ax1.axhline(commit_ms, color="#6b7280", linestyle=":", linewidth=1.3,
                label=f"docker commit 1x ref ({commit_ms:.0f} ms)")
    ax1.set_xticks(ks)
    ax1.set_xlim(0.2, 16.7)
    ax1.set_xlabel("Parallel Branches (K)")
    ax1.set_ylabel("Branch Creation Median Time (ms)")
    ax1.set_title("(a) K-Way Sandbox Branching (250 files, 12.7 MiB)")
    ax1.set_ylim(0, 1480)
    ax1.grid(alpha=0.28)
    ax1.legend(loc="upper left", fontsize=6.4, frameon=True, framealpha=0.92)

    # Annotate rollback speeds in bottom-right of Panel A
    ax1.text(
        0.97, 0.06,
        "Single-branch rollback:\n"
        "• os.link: 0.66–0.69 ms\n"
        "• APFS cp -cR: 57–62 ms\n"
        "• cp -R: 100–110 ms",
        transform=ax1.transAxes, ha="right", va="bottom", fontsize=6.4,
        bbox=dict(boxstyle="round,pad=0.3", facecolor="#f8fafc", edgecolor="#cbd5e1", lw=0.7),
    )

    # Panel B: Human CLI vs Agent-Native Warm RPC
    ops = ["search", "read_stat", "tree_list"]
    op_labels = ["Search\n(grep vs RPC)", "Read+Stat\n(ls+nl vs RPC)", "Tree List\n(find -ls vs RPC)"]
    cli_lat = [bb["human_cli"][o]["latency"]["median_ms"] for o in ops]
    rpc_lat = [bb["agent_native_rpc"][o]["latency"]["median_ms"] for o in ops]
    speedups = [bb["agent_native_rpc"][o]["speedup_vs_cli"] for o in ops]
    red_pcts = [bb["agent_native_rpc"][o]["payload_reduction_pct"] for o in ops]

    x = np.arange(len(ops))
    w = 0.34
    b1 = ax2.bar(x - w / 2, cli_lat, width=w, color="#dc2626", edgecolor="0.2", linewidth=0.5, label="Human CLI (sh -c)")
    b2 = ax2.bar(x + w / 2, rpc_lat, width=w, color="#1f77b4", edgecolor="0.2", linewidth=0.5, hatch="//", label="Agent-Native Warm RPC")

    for i in range(len(ops)):
        ax2.text(x[i] - w / 2, cli_lat[i] + 0.6, f"{cli_lat[i]:.1f}", ha="center", va="bottom", fontsize=6.5, color="#991b1b")
        ax2.text(x[i] + w / 2, rpc_lat[i] + 0.6, f"{rpc_lat[i]:.1f}", ha="center", va="bottom", fontsize=6.5, color="#1e40af")
        badge = f"{speedups[i]:.1f}x faster\n-{red_pcts[i]:.1f}% B"
        top_y = max(cli_lat[i], rpc_lat[i]) + 3.4
        ax2.text(x[i] + 0.08, top_y, badge, ha="center", va="bottom", fontsize=6.3, fontweight="bold",
                 color="#1e3a8a", bbox=dict(boxstyle="round,pad=0.18", facecolor="#eff6ff", edgecolor="#93c5fd", lw=0.6))

    ax2.set_xticks(x)
    ax2.set_xticklabels(op_labels, fontsize=7.5)
    ax2.set_ylabel("Median Call Latency (ms)")
    ax2.set_ylim(0, 39.5)
    ax2.set_title("(b) Human-Centric CLI Tax vs. Agent-Native RPC (n=30)")
    ax2.grid(axis="y", alpha=0.28)
    ax2.legend(loc="upper right", fontsize=6.7, frameon=True, framealpha=0.92)

    fig.tight_layout(w_pad=2.0)
    save_fig(fig, "fig_sandbox_branching_bench")


def main():
    cs.apply_style()
    plot_architecture()
    plot_benchmarks()
    print(f"Wrote new figures to {OUT_DIR}")


if __name__ == "__main__":
    main()
