"""Per-turn timeline of one live recording: stacked bucket time per turn index.
Criterion trace (provenance only): WR-004. Slot: turn_timeline (figures/manifest.json).
Selection rule: baseline arm, native (live) level, recordings NOT timed out; among them the
recording whose turn count is the median (lower median; ties -> alphabetical task_id, rep).
"""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import numpy as np
import pandas as pd
from common_style import (apply_style, new_panel, series_style, label_for, bar_kw,
                          BUCKET_KEYS, tight_axes, clean_top, place_legend_rects, save_panel, RESULTS_DIR, ROOT)

STEM = "turn_timeline"
apply_style()
d = pd.read_csv(RESULTS_DIR / "per_turn.csv")
d["level"] = d["level"].astype(str)
nat = d[(d.arm == "baseline") & (d.level == "native")]
rec = nat.groupby(["task_id", "rep"]).agg(turns=("turn", "size"), to=("timed_out_run", "max")).reset_index()
cand = rec[~rec.to].sort_values(["turns", "task_id", "rep"]).reset_index(drop=True)
pick = cand.iloc[(len(cand) - 1) // 2]
sel = nat[(nat.task_id == pick.task_id) & (nat.rep == pick.rep)].sort_values("turn")
x = sel.turn.to_numpy()
fig, ax = new_panel(STEM)
bottom = np.zeros(len(sel))
handles = []
for k in BUCKET_KEYS:
    v = sel[k + "_ms"].to_numpy() / 1000.0
    b = ax.bar(x, v, bottom=bottom, width=1.0, label=label_for(k), **bar_kw(k))
    handles.append(b)
    bottom += v
ymax = float(bottom.max())
xt = sorted({int(x.min()), int(x.max()), *range(0, int(x.max()) + 1, 4)})
ax.set_xlabel("Turn index")
ax.set_ylabel("Time per turn (s)")
ytop, yt = clean_top(ymax)   # next clean tick above the tallest bar
tight_axes(ax, xlim=(x.min() - 0.5, x.max() + 0.5), ylim=(0, ytop), xticks=xt, yticks=yt)
ax.set_xticks([t for t in xt])
ax.set_xlim(x.min() - 0.5, x.max() + 0.5)
ax.set_yticks(yt)
ax.set_yticklabels(["%g" % t for t in yt])
# Legend: measured placement (all in-axes corners tested against the bar grid); outside band only if none is clean.
from matplotlib.patches import Patch
proxies = [Patch(**bar_kw(k)) for k in BUCKET_KEYS]
leg = place_legend_rects(ax, proxies, [label_for(k) for k in BUCKET_KEYS])
hidden = leg.hidden_points
best_in_axes_hidden = (leg.hidden_config, getattr(leg, "outside", False))
save_panel(fig, STEM)
# caption, every number derived from the same file
tot = {k: sel[k + "_ms"].sum() / 1000 for k in BUCKET_KEYS}
cap = ("Time per turn for one live (native-speed) recording of the unmodified agent on the task %s (repeat %s), "
       "stacked by bucket: generation, TTFT plus round trip, tool execution, and harness overhead. "
       "The recording has %d turns and %.1f s of summed bucket time (generation %.1f s, TTFT plus round trip %.1f s, "
       "tool execution %.1f s, harness overhead %.1f s). It is the recording with the median turn count (%d) among the %d "
       "baseline live recordings that did not hit the agent timeout; the %d timed-out recordings are excluded. "
       "One recording, not an aggregate; per-turn values are single measurements without uncertainty."
       % (pick.task_id, pick.rep[-1], len(sel), sum(tot.values()), tot["generation"], tot["ttft_roundtrip"],
          tot["tool_execution"], tot["harness_overhead"], pick.turns, len(cand), int(rec.to.sum())))
(ROOT / "figures" / "captions").mkdir(parents=True, exist_ok=True)
(ROOT / "figures" / "captions" / "turn_timeline.txt").write_text(cap + "\n")
print("selected", pick.task_id, pick.rep, "turns", pick.turns, "legend_hidden", hidden, "best_in_axes_hidden", best_in_axes_hidden, "ymax", ymax)
