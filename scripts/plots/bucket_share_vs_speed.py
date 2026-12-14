"""Bucket share vs token speed (baseline arm, registered median per-turn share, p25-p75 band).
Criterion trace (provenance only): WR-002. Inputs: results/final/levels_curve.csv, results.json.
"""
import csv, json
import numpy as np
from matplotlib.lines import Line2D
from common_style import (apply_style, new_panel, band, tight_axes, series_style, label_for,
                          place_legend, save_panel, clean_top, SPEED_AXIS_LABEL, HOLLOW_FACE, BUCKET_KEYS, RESULTS_DIR, FIG_DIR, MARKERS, COLORS)

STEM = "bucket_share_vs_speed"
ARM = "baseline"
LEVELS = ["30", "100", "300", "1000", "native"]

rows = {r["level"]: r for r in csv.DictReader(open(RESULTS_DIR / "levels_curve.csv"))
        if r["arm"] == ARM and r["subset"] == "all_runs"}
res = json.load(open(RESULTS_DIR / "results.json"))["levels"][ARM]
x = np.array([float(rows[l]["speed_tok_s"]) for l in LEVELS])

apply_style()
fig, ax = new_panel(STEM)
ymin, ymax = np.inf, -np.inf
for b in BUCKET_KEYS:
    st = series_style(b)
    y = np.array([float(rows[l]["reg_median_turn_share_" + b]) for l in LEVELS]) * 100
    lo = np.array([res[l]["registered_median_per_turn_share"][b]["p25"] for l in LEVELS]) * 100
    hi = np.array([res[l]["registered_median_per_turn_share"][b]["p75"] for l in LEVELS]) * 100
    ymin, ymax = min(ymin, lo.min()), max(ymax, hi.max())
    band(ax, x, lo, hi, b)
    ax.plot(x[:4], y[:4], label=label_for(b), color=st["color"], marker=st["marker"],
            linestyle=st["linestyle"], zorder=3)
    ax.plot(x[3:], y[3:], color=st["color"], linestyle=st["linestyle"], zorder=3)
    ax.plot(x[4:], y[4:], color=st["color"], marker=st["marker"], linestyle="none",
            markerfacecolor=HOLLOW_FACE, zorder=4)
ax.set_xscale("log")
ax.set_xlabel(SPEED_AXIS_LABEL)
ax.set_ylabel("Median per-turn share (%)")
xt = [30, 100, 300, 1000, float(x[-1])]
ytop, _yt = clean_top(ymax)   # round top tick above the highest band edge so the band clears the frame
tight_axes(ax, xlim=(x[0], x[-1]), ylim=(ymin, ytop), xticks=xt, yticks=[0, 20, 40, 60, 80, 100])
ax.set_xticks(xt)
ax.set_xticklabels(["30", "100", "300", "1000", "%d" % round(x[-1])])
ax.minorticks_off()
ax.set_yticklabels(["%d" % round(t) for t in ax.get_yticks()])
handles, labels = ax.get_legend_handles_labels()
# neutral hollow marker (not a bucket colour) = the live native point of every bucket
handles.append(Line2D([], [], color=COLORS["native_live"], marker=MARKERS["native_live"], linestyle="none",
                      markerfacecolor=HOLLOW_FACE, markeredgecolor=COLORS["native_live"]))
labels.append(label_for("native_live"))
# Measured placement (lines + p25-p75 band polygons sampled on a 3 px grid): try compact legends,
# keep the first that hides zero samples inside the axes; outside band only if none does.
leg = None
for ncol, fs in ((1, 6), (2, 6), (1, 6.5), (2, 6.5)):
    cand = place_legend(ax, handles, labels, ncol=ncol, fontsize=fs, columnspacing=0.8, handlelength=1.6,
                        labelspacing=0.25, borderpad=0.3, borderaxespad=0.3)
    if not getattr(cand, "outside", False):
        leg = cand
        break
    cand.remove()
if leg is None:
    leg = place_legend(ax, handles, labels, ncol=2, fontsize=6.5, columnspacing=0.8, handlelength=1.6,
                       labelspacing=0.25, borderpad=0.3)
base = save_panel(fig, STEM, "")
print("legend hidden points:", leg.hidden_points, "loc:", leg._loc)

# caption, every number derived from the same files
n_runs = res["30"]["n_runs"]; n_turns = res["30"]["n_turns"]; n_to = res["30"]["n_runs_timed_out"]
n_tasks = res["30"]["n_tasks"]
assert all(res[l]["n_runs"] == n_runs and res[l]["n_turns"] == n_turns and
           res[l]["n_runs_timed_out"] == n_to for l in LEVELS)
cap = ("Share of per-turn time spent in each of four buckets (generation, TTFT plus round trip, tool execution, "
       "harness overhead) versus paced decode speed on a log axis, for the baseline arm. Lines are the median over all "
       "%d turns of the per-turn share; bands span the 25th to 75th percentile. Each paced level pools %d recordings "
       "from %d tasks, including the %d recordings that hit the wall-clock timeout. The 30, 100, 300 and 1000 tok/s "
       "points are paced replay of the recorded runs (decode speed throttled, time to first token held at the recorded value); the hollow rightmost points are the "
       "live native runs, placed at their measured pooled generation speed of %.0f tok/s. Shares are per-turn medians, "
       "not pooled time shares, so the four medians need not sum to 100%%.\n"
       % (n_turns, n_runs, n_tasks, n_to, x[-1]))
(FIG_DIR / "captions").mkdir(exist_ok=True)
(FIG_DIR / "captions" / (STEM + ".txt")).write_text(cap)
print(cap)
