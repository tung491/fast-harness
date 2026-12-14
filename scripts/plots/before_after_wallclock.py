"""Before/after wall-clock by speed level. Plots e2e_wall_s_per_run.mean verbatim from results.json
(levels.<arm>.<level>), the same run set and wall-clock definition as the latency table (30 runs per cell,
29 for the fix at 1000 tok/s). Criterion trace (provenance only): WR-002.
Note: levels_curve.csv mean_total_s is a bucket-sum mean over a 29-run fix set and is NOT plotted.
Rerun: uv run --with matplotlib --with numpy python before_after_wallclock.py"""
import json
from common_style import *

STEM = "before_after_wallclock"
apply_style()
R = json.load(open(RESULTS_DIR / "results.json"))["levels"]
val = {(a, l): R[a][l]["e2e_wall_s_per_run"]["mean"] for a in ARM_KEYS for l in LEVEL_KEYS}
nrun = {(a, l): R[a][l]["e2e_wall_s_per_run"]["n"] for a in ARM_KEYS for l in LEVEL_KEYS}
ys = [val[(a, l)] for a in ARM_KEYS for l in LEVEL_KEYS]
lo, hi = min(ys), max(ys)
x = list(range(len(LEVEL_KEYS)))
fig, ax = new_panel(STEM)
hs = []
for a in ARM_KEYS:
    h, = ax.plot(x, [val[(a, l)] for l in LEVEL_KEYS], label=label_for(a), **series_style(a))
    hs.append(h)
ax.set_xlabel(SPEED_AXIS_LABEL)
ax.set_ylabel("Mean wall-clock (s)")
ax.set_xticks(x)
ax.set_xticklabels([label_for(l) if l == "native" else l for l in LEVEL_KEYS])
ax.set_xlim(0, len(x) - 1)
ytop, yt = clean_top(hi)   # zero-based, round top tick strictly above the max so end markers clear the frame
ax.set_ylim(0, ytop)
ax.set_yticks(yt)
ax.set_yticklabels(["%g" % t for t in yt])
for ln in ax.lines: ln.set_clip_on(False)
leg = place_legend(ax, hs, [label_for(a) for a in ARM_KEYS])
print("legend hidden points:", leg.hidden_points, "loc:", leg._loc)
save_panel(fig, STEM)
n_base = {nrun[("baseline", l)] for l in LEVEL_KEYS}
n_fix_main = sorted({nrun[("fix", l)] for l in LEVEL_KEYS if l != "1000"})
assert n_base == {30} and n_fix_main == [30], nrun
tmin, tmax = timeout_range_s()
n_to = sorted({R[a][l]["n_runs_timed_out"] for a in ARM_KEYS for l in LEVEL_KEYS})
assert n_to == [5], n_to
cap = ("Mean wall-clock time per task run (s), including rate-limit wait, for the baseline and the fix at paced decode speeds of "
       "30, 100, 300 and 1000 tok/s and native. The four paced levels replay recorded responses with decode speed throttled and time to first token held at the recorded value; "
       "native is live. Each point is the mean over all runs, including the %d runs per cell that hit the "
       "per-task agent timeout (%d to %d s depending on the task; right-censored), so means are lower bounds for those runs. "
       "n = %d runs per point; the fix at 1000 tok/s has n = %d. No interval is shown."
       % (n_to[0], tmin, tmax, n_base.pop(), nrun[("fix", "1000")]))
(FIG_DIR / "captions").mkdir(exist_ok=True)
(FIG_DIR / "captions" / (STEM + ".txt")).write_text(cap + "\n")
print(cap)
