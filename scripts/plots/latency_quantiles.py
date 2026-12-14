"""Latency quantiles table (per-turn and per-run wall clock, p50/p95, per arm and speed level).
Spec trace (provenance only): WR-005. Quantiles are read verbatim from results/final/results.json
(levels.<arm>.<level>.turn_net_ms and .e2e_wall_s_per_run); nothing is recomputed.
Emits figures/latency_quantiles.tex (booktabs tabular only) and figures/captions/latency_quantiles.txt.
"""
import json
from common_style import SPEED_AXIS_LABEL, FIG_DIR, RESULTS_DIR, ARM_KEYS, LEVEL_KEYS, label_for, figsize_for_include

figsize_for_include("latency_quantiles")  # asserts a declared include width (columnwidth)
R = json.load(open(RESULTS_DIR / "results.json"))["levels"]

rows, ns_turn, ns_run, to = [], set(), set(), set()
for arm in ARM_KEYS:
    for i, lv in enumerate(LEVEL_KEYS):
        c = R[arm][lv]
        t, w = c["turn_net_ms"], c["e2e_wall_s_per_run"]
        ns_turn.add((arm, lv, t["n"])); ns_run.add((arm, lv, w["n"])); to.add(c["n_runs_timed_out"])
        lvl = label_for(lv).replace(" tok/s", "")
        lvl = lvl + "\\textsuperscript{a}" if lv == "native" else lvl
        first = ("\\multirow{5}{*}{%s}" % label_for(arm)) if i == 0 else ""
        rows.append("%s & %s & %.2f & %.2f & %.1f & %.1f \\\\" % (
            first, lvl, t["median"] / 1000, t["p95"] / 1000, w["median"], w["p95"]))
    rows.append("\\midrule" if arm != ARM_KEYS[-1] else "\\bottomrule")

tex = ["\\begin{tabular}{llrrrr}", "\\toprule",
       " & & \\multicolumn{2}{c}{Per turn (s)} & \\multicolumn{2}{c}{Per run (s)} \\\\",
       "\\cmidrule(lr){3-4}\\cmidrule(lr){5-6}",
       "Arm & " + SPEED_AXIS_LABEL + " & p50 & p95 & p50 & p95 \\\\", "\\midrule"] + rows
# tabular must be self-contained; multirow needs the package, so use plain first-row labels instead
tex = [l.replace("\\multirow{5}{*}{", "{").replace("\\multirow{5}{*}{", "{") for l in tex]
(FIG_DIR / "latency_quantiles.tex").write_text("\n".join(tex) + "\n\\end{tabular}\n" if False else "\n".join(tex[:-1] + [tex[-1]]) + "\n\\end{tabular}\n")

nt = sorted({n for _, _, n in ns_turn}); nr = sorted({n for _, _, n in ns_run})
odd_t = [(a, l, n) for a, l, n in ns_turn if n != max(nt)]
odd_r = [(a, l, n) for a, l, n in ns_run if n != max(nr)]
cap = ("Wall-clock latency quantiles (p50 and p95, seconds) per turn (generation, first-token and round trip, tool execution and harness overhead) and per task run (agent start to end, including rate-limit wait), "
       "for the baseline and fix arms at each speed level. Per-turn quantiles pool %d turns (baseline) and %d turns (fix) per level; "
       "per-run quantiles are over %d runs per cell (3 repetitions of 10 tasks)%s. "
       "Runs that hit the agent timeout (%s per cell) are included at their recorded duration, so run quantiles are right-censored; "
       "timeout limits differ by task (600 to 1800 s). "
       "Speeds of 30 to 1000 tok/s are paced replay of recorded responses (decode speed throttled, time to first token held at the recorded value); "
       "native is live. a: live, unpaced.") % (
    R["baseline"]["native"]["turn_net_ms"]["n"], R["fix"]["native"]["turn_net_ms"]["n"], max(nr),
    ("; fix at 1000 tok/s has %d runs and %d turns (one run excluded)" % (R["fix"]["1000"]["e2e_wall_s_per_run"]["n"], R["fix"]["1000"]["turn_net_ms"]["n"])) if odd_r else "",
    "5" if to == {5} else "/".join(map(str, sorted(to))))
(FIG_DIR / "captions").mkdir(exist_ok=True)
(FIG_DIR / "captions" / "latency_quantiles.txt").write_text(cap + "\n")
print(cap, odd_t, odd_r, to)
