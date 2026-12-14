#!/usr/bin/env python3
"""Self-test of analyze.py on (1) the real pilot trace live_003 and (2) the SYNTHETIC fixture.
Reads outputs produced by run_selftest.sh; writes results/analysis_selftest/selftest_report.json.
Exit 0 iff every check passes."""
import csv
import json
import os
import sys

sys.dont_write_bytecode = True
FH = "/Users/tung491/orca/projects/fast_harness"
OUT = FH + "/results/analysis_selftest"
LIVE = OUT + "/live_003"
SYN = OUT + "/synthetic"
GT = json.load(open(OUT + "/synthetic_fixture/ground_truth.json"))
PILOT = json.load(open(FH + "/results/pilot/pilot_summary.json"))
checks = []


def chk(name, ok, detail=""):
    checks.append({"check": name, "pass": bool(ok), "detail": detail})


def rows_jsonl(p):
    return [json.loads(l) for l in open(p) if l.strip()]


def provenance(d):
    bad = 0
    for fn in ("runs.csv", "aggregates.csv", "paired.csv", "timemodel.csv"):
        p = os.path.join(d, fn)
        if not os.path.isfile(p):
            bad += 1; continue
        for r in csv.DictReader(open(p)):
            src = r.get("source_run_dir") or r.get("source_run_dirs") or ""
            paths = [x for x in src.split(";") if x]
            if not paths or not all(os.path.isdir(x) for x in paths):
                bad += 1
    return bad


# ---------------- (1) live_003 vs pilot_summary.json
r = rows_jsonl(LIVE + "/runs.jsonl")
chk("live_003: exactly one run row", len(r) == 1, str(len(r)))
r = r[0]
P = PILOT
for k, pk, tol in [("turns", "turns", 0), ("llm_requests", "llm_requests", 0), ("tool_calls", "tool_calls", 0),
                   ("input_tokens", "input_tokens_uncached", 0), ("cache_read_tokens", "cache_read_tokens", 0),
                   ("output_tokens", "output_tokens", 0), ("spend_usd", "api_spend_usd", 1e-4),
                   ("rate_limit_wait_s", "rate_limit_wait_s", 0.01), ("e2e_wall_s", "agent_span_s", 0.01)]:
    chk(f"live_003: {k} == pilot_summary.{pk}", abs(r[k] - P[pk]) <= tol, f"{r[k]} vs {P[pk]}")
for b, v in P["bucket_totals_s"].items():
    chk(f"live_003: bucket {b} within 1 ms of pilot_summary", abs(r[f"bucket_{b}_s"] - v) <= 0.001 + 5e-4,
        f"{r[f'bucket_{b}_s']:.4f} vs {v}")  # pilot_summary rounds to 1 ms
chk("live_003: task_pass == False", r["task_pass"] is False, str(r["task_pass"]))
chk("live_003: net e2e = buckets + gaps (<=1 ms)",
    abs(r["e2e_wall_net_s"] - r["bucket_sum_s"] - r["between_turn_gap_s"]) < 0.05,
    f"{r['e2e_wall_net_s']} vs {r['bucket_sum_s']}+{r['between_turn_gap_s']} (agent start/end slack)")
chk("live_003: rate-limit wait separate from buckets", r["e2e_wall_s"] - r["e2e_wall_net_s"] == r["rate_limit_wait_s"])
chk("live_003: censoring flagged", r["agent_timed_out"] is True and "censored" in r["notes"])
ag = json.load(open(LIVE + "/aggregates.json"))[0]
chk("live_003: n=1 spread stated", ag["e2e_wall_net_s_spread_kind"] == "single run, no spread" and ag["achieved_repeats"] == 1)
tm = json.load(open(LIVE + "/timemodel.json"))[0]
chk("live_003: measured crossover marked not determinable", tm["measured_crossover_tok_s"] is None and
    tm["measured_crossover_status"].startswith("not determinable"), tm["measured_crossover_status"])
chk("live_003: predicted crossover = out/nongen", abs(tm["predicted_crossover_tok_s"] - r["output_tokens"] / r["nongen_s"]) < 1e-6,
    f"{tm['predicted_crossover_tok_s']:.3f}")
chk("live_003: provenance on every row", provenance(LIVE) == 0)

# ---------------- (2) synthetic fixture
sr = rows_jsonl(SYN + "/runs.jsonl")
chk("synthetic: 2x5x3x2 = 60 run rows", len(sr) == 60, str(len(sr)))
chk("synthetic: every row labelled synthetic", all(x["synthetic"] for x in sr))
chk("synthetic: fixture only under results/analysis_selftest", all(x["source_run_dir"].startswith(OUT + "/") for x in sr))
sag = json.load(open(SYN + "/aggregates.json"))
chk("synthetic: 20 aggregate cells, each 3 repeats", len(sag) == 20 and all(a["achieved_repeats"] == 3 for a in sag))
chk("synthetic: n=3 spread kind is min-max", all(a["e2e_wall_net_s_spread_kind"].startswith("min-max (n=3") for a in sag))
bfail = [a for a in sag if a["task_id"] == "SYNTH-B" and a["arm"] == "baseline"]
chk("synthetic: pass/fail counted (SYNTH-B baseline 2/3)", all(a["n_pass"] == 2 and a["n_fail"] == 1 for a in bfail))
rl = [x for x in sr if x["task_id"] == "SYNTH-A" and x["level"] == "100" and x["repeat"] == "2"]
chk("synthetic: injected 20 s rate-limit wait recovered and excluded",
    len(rl) == 2 and all(abs(x["rate_limit_wait_s"] - 20.0) < 1e-6 and abs(x["e2e_wall_s"] - x["e2e_wall_net_s"] - 20.0) < 1e-6 for x in rl))
nrl = [x for x in sr if not (x["task_id"] == "SYNTH-A" and x["level"] == "100" and x["repeat"] == "2")]
chk("synthetic: zero rate-limit wait elsewhere", all(x["rate_limit_wait_s"] == 0 for x in nrl))
# e2e medians vs truth
worst = 0.0
for a in sag:
    exp = GT["truth"][f"{a['task_id']}|{a['arm']}"]["expected_e2e_net_s"][a["level"]]
    worst = max(worst, abs(a["e2e_wall_net_s_median"] - exp) / exp * 100)
chk("synthetic: median e2e within 3% of noise-free truth", worst <= 3.0, f"worst {worst:.2f}%")
# crossover
stm = json.load(open(SYN + "/timemodel.json"))
errs_pred, errs_meas, det = [], [], []
for t in stm:
    true = GT["truth"][f"{t['task_id']}|{t['arm']}"]["crossover_tok_s"]
    ep = abs(t["predicted_crossover_tok_s"] - true) / true * 100
    em = abs(t["measured_crossover_tok_s"] - true) / true * 100 if t["measured_crossover_tok_s"] else None
    errs_pred.append(ep); errs_meas.append(em)
    det.append({"task": t["task_id"], "arm": t["arm"], "true": true, "predicted": t["predicted_crossover_tok_s"],
                "measured": t["measured_crossover_tok_s"], "pred_err_pct": ep, "meas_err_pct": em,
                "status": t["measured_crossover_status"], "discrepancy_pct": t["discrepancy_pct"]})
chk("synthetic: 4 time-model rows (2 tasks x 2 arms)", len(stm) == 4)
chk("synthetic: predicted crossover within 5% of truth", max(errs_pred) <= 5.0, f"max {max(errs_pred):.2f}%")
chk("synthetic: measured crossover found and within 5%", all(e is not None and e <= 5.0 for e in errs_meas),
    str([round(e, 2) if e is not None else None for e in errs_meas]))
# paired
sp = json.load(open(SYN + "/paired.json"))
chk("synthetic: 10 paired rows (2 tasks x 5 levels), 3 pairs each", len(sp) == 10 and all(p["n_pairs"] == 3 for p in sp))
wsp = 0.0
for p in sp:
    tb = GT["truth"][f"{p['task_id']}|baseline"]["expected_e2e_net_s"][p["level"]]
    tf = GT["truth"][f"{p['task_id']}|fix-synthetic"]["expected_e2e_net_s"][p["level"]]
    wsp = max(wsp, abs(p["speedup_of_medians"] - tb / tf) / (tb / tf) * 100)
chk("synthetic: paired speedup within 5% of truth", wsp <= 5.0, f"worst {wsp:.2f}%")
chk("synthetic: paired spread reported", all(p["paired_diff_s_min"] is not None and p["paired_diff_s_max"] is not None for p in sp))
chk("synthetic: provenance on every row", provenance(SYN) == 0)

ok = all(c["pass"] for c in checks)
rep = {"selftest_pass": ok, "n_checks": len(checks), "n_failed": sum(not c["pass"] for c in checks),
       "crossover_recovered_err_pct": max(errs_pred), "measured_crossover_err_pct_max": max(e for e in errs_meas if e is not None) if any(errs_meas) else None,
       "e2e_median_err_pct_max": worst, "paired_speedup_err_pct_max": wsp,
       "crossover_detail_SYNTHETIC": det, "checks": checks}
json.dump(rep, open(OUT + "/selftest_report.json", "w"), indent=2)
print(json.dumps({k: rep[k] for k in ("selftest_pass", "n_checks", "n_failed", "crossover_recovered_err_pct")}))
for c in checks:
    if not c["pass"]:
        print("FAIL:", c["check"], c["detail"])
sys.exit(0 if ok else 1)
