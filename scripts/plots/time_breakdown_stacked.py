"""Four-bucket stacked bar of mean time PER TURN, per speed level and arm.
Provenance: spec figure requirement for a per-turn time breakdown (criterion id kept out of reader text).
Source: results/final/results.json levels.<arm>.<level>.pooled_time_s / n_turns (committed pooled bucket
seconds over all turns of all recordings, timed-out recordings included); cross-checked against the
per_turn.csv bucket means (must agree to 1e-6 relative).
"""
import csv, json, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import numpy as np
import pandas as pd
from matplotlib.patches import Patch
from common_style import *

STEM = "time_breakdown_stacked"
apply_style()
res = json.load(open(RESULTS_DIR / "results.json"))["levels"]
pt = pd.read_csv(RESULTS_DIR / "per_turn.csv", dtype={"level": str})
excluded = []
per_turn_s = {}   # (arm, level) -> bucket -> mean seconds per turn
for arm in ARM_KEYS:
    for lv in LEVEL_KEYS:
        r = res[arm][lv]
        n = r["n_turns"]
        d = {b: r["pooled_time_s"][b] / n for b in BUCKET_KEYS}
        sub = pt[(pt.arm == arm) & (pt.level == lv)]
        if len(sub) != n:   # committed results exclude one recording (no verdict); do not recompute, flag
            print("FLAG per_turn.csv has %d turns for %s/%s, results.json commits %d; committed value plotted" % (len(sub), arm, lv, n))
            excluded.append((arm, lv, len(sub) - n))
            per_turn_s[(arm, lv)] = d
            continue
        for b in BUCKET_KEYS:
            chk = sub[b + "_ms"].mean() / 1000.0
            assert abs(chk - d[b]) <= 1e-6 * max(1.0, abs(d[b])), (arm, lv, b, chk, d[b])
        per_turn_s[(arm, lv)] = d
assert len(per_turn_s) == 10

fig, ax = new_panel(STEM)
bw = 0.4
xs_major, xs_minor, minor_lab = [], [], []
tot = {}
for i, lv in enumerate(LEVEL_KEYS):
    for j, arm in enumerate(ARM_KEYS):
        x = i * 1.2 + (j - 0.5) * bw
        bottom = 0.0
        for b in BUCKET_KEYS:
            v = per_turn_s[(arm, lv)][b]
            ax.bar(x, v, bw, bottom=bottom, clip_on=False, **bar_kw(b))
            bottom += v
        tot[(arm, lv)] = bottom
        xs_minor.append(x); minor_lab.append(label_for(arm))
    xs_major.append(i * 1.2)
ax.set_xticks(xs_minor, minor=True)
ax.set_xticklabels(minor_lab, minor=True, rotation=90, fontsize=6, ha="center", va="top")
ax.set_xticks(xs_major)
ax.set_xticklabels([LABELS[l] if l == "native" else l for l in LEVEL_KEYS])
ax.tick_params(axis="x", which="major", length=0, pad=33)
ax.tick_params(axis="x", which="minor", length=2, pad=1)
ax.grid(False, axis="x")
ymax = max(tot.values())
xlim = (xs_minor[0] - bw / 2, xs_minor[-1] + bw / 2)
ax.set_xlim(*xlim)
ytop, yt = clean_top(ymax)   # next clean tick above the tallest bar: its top edge clears the frame
ax.set_ylim(0, ytop)
ax.set_yticks(yt)
ax.set_yticklabels(["%g" % t for t in yt])
ax.margins(0)
for sp in ax.spines.values():
    sp.set_zorder(10)   # spines above the bars: first and last bar sit symmetrically on both spines
plt.setp(ax.get_xticklabels(minor=True), rotation=90, fontsize=6, ha="center", va="top")
ax.set_xlabel(SPEED_AXIS_LABEL)
ax.set_ylabel("Mean time per turn (s)")
hs = [Patch(**bar_kw(b)) for b in BUCKET_KEYS]
leg = place_legend_rects(ax, hs, [label_for(b) for b in BUCKET_KEYS])
print("legend hidden points:", leg.hidden_points, "outside:", getattr(leg, "outside", False))
save_panel(fig, STEM)

# caption: every number derived from the same sources
nt = {(a, l): res[a][l]["n_turns"] for a in ARM_KEYS for l in LEVEL_KEYS}
rng = lambda arm: (min(tot[(arm, l)] for l in LEVEL_KEYS), max(tot[(arm, l)] for l in LEVEL_KEYS))
cap = ("Mean time per turn (seconds) split into generation, TTFT plus round trip, tool execution and harness overhead, "
       "for the baseline (left bar of each pair) and the fix (right bar) at each paced decode speed. Each bucket is the pooled "
       "bucket time over all turns of all recordings divided by the number of turns (%d to %d turns per bar), including "
       "recordings that hit the per-task agent timeout (%d to %d s depending on the task). Speed levels 30, 100, 300 and 1000 tok/s are paced replay of recorded "
       "conversations (decode speed throttled, time to first token held at the recorded value); only Native is live. Mean total per turn ranges from %.1f to %.1f s (baseline) "
       "and %.1f to %.1f s (fix). This is a pooled mean in seconds, not the median per-turn share shown in the bucket-share figure; "
       "the arms are different conversations, so their turn counts and bucket means differ. Harness overhead is below %.2f s per turn "
       "and not visible. The fix at 1000 tok/s covers %d of %d recordings (%d turns); one recording lacking a verdict is excluded."
       ) % (min(nt.values()), max(nt.values()), *timeout_range_s(), *rng("baseline"), *rng("fix"),
            round(max(per_turn_s[k]["harness_overhead"] for k in per_turn_s) + 0.005, 2),
            res["fix"]["1000"]["n_runs"], res["fix"]["30"]["n_runs"], res["fix"]["1000"]["n_turns"])
(FIG_DIR / "captions").mkdir(exist_ok=True)
open(FIG_DIR / "captions" / (STEM + ".txt"), "w").write(cap + "\n")
print(cap)
