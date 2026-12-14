#!/usr/bin/env python3
"""Analysis pipeline: run directories -> results tables (RR-004a, RR-004b, RR-007, RR-008, RR-009, RR-010,
SC-004, SC-005). Pure stdlib (no numpy in the workspace python). No network, no API calls.

A run directory is any directory holding meta.json plus timing.jsonl and/or summary.json
(layout of experiments_note/run_protocol.md section 11 and experiments/runs/pilot/live_NNN).
Bucket times are recomputed from timing.jsonl with experiments/buckets.py (imported read-only);
if timing.jsonl is absent, summary.json bucket_totals_ms is used and the row says so.

Outputs (all under --out):
  runs.jsonl / runs.csv     one row per (task, arm, level, repeat) run, with source_run_dir
  aggregates.csv/.json      per (task, arm, level): n, median, p95 or min/max spread, pass count
  paired.csv/.json          fix vs baseline per (task, level): paired diff and speedup with spread
  timemodel.csv/.json       Amdahl fit per (task, arm): predicted vs measured crossover speed
  manifest.json             inputs, definitions, caveats
Every row carries the run-directory path(s) it was computed from.

Definitions
  e2e_wall_s        agent_span (agent_start -> agent_end/settled) incl. rate-limit wait (raw)
  e2e_wall_net_s    e2e_wall_s - rate_limit_wait_s  (primary end-to-end metric, RR-009 separation)
  bucket_*_s        four buckets from buckets.py (non-rate-limited turns only)
  share_*           bucket / sum of the four buckets
  speed_tok_s       paced level: nominal R from level name/meta; native: measured
                    output_tokens(non-rate-limited turns) / generation_s
  time model        gen(s) = a / s, nongen(s) = b (ttft+tool+overhead fixed); crossover s* = a / b
                    a fitted by least squares through the origin of gen_s on 1/s over all runs of the
                    (task, arm); b = mean nongen_s.  Measured crossover: log-log interpolation of the
                    per-level median gen/nongen ratio between the two tested speeds that bracket 1.
"""
from __future__ import annotations

import argparse
import csv
import importlib.util
import json
import math
import os
import statistics
import sys

sys.dont_write_bytecode = True  # do not write __pycache__ into experiments/ (not owned)

HERE = os.path.dirname(os.path.abspath(__file__))
BUCKETS_PY = os.path.abspath(os.path.join(HERE, "..", "buckets.py"))
BUCKETS = ("generation", "ttft_roundtrip", "tool_execution", "harness_overhead")
P95_MIN_N = 20  # below this p95 is not reported; min/max spread is reported instead


def _load_buckets_module():
    spec = importlib.util.spec_from_file_location("fh_buckets", BUCKETS_PY)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


BK = _load_buckets_module()


# ----------------------------------------------------------------------------- helpers
def _read_json(p):
    try:
        with open(p, encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return None


def percentile(xs, q):
    """Linear interpolation (numpy 'linear' / type 7)."""
    xs = sorted(xs)
    if not xs:
        return None
    if len(xs) == 1:
        return xs[0]
    pos = (len(xs) - 1) * q
    lo = math.floor(pos)
    hi = min(lo + 1, len(xs) - 1)
    return xs[lo] + (xs[hi] - xs[lo]) * (pos - lo)


def spread_stats(xs, prefix):
    xs = [x for x in xs if x is not None and not (isinstance(x, float) and math.isnan(x))]
    n = len(xs)
    out = {f"{prefix}_n": n}
    if n == 0:
        out.update({f"{prefix}_median": None, f"{prefix}_p95": None, f"{prefix}_min": None,
                    f"{prefix}_max": None, f"{prefix}_spread_kind": "no data"})
        return out
    out[f"{prefix}_median"] = statistics.median(xs)
    out[f"{prefix}_min"] = min(xs)
    out[f"{prefix}_max"] = max(xs)
    if n >= P95_MIN_N:
        out[f"{prefix}_p95"] = percentile(xs, 0.95)
        out[f"{prefix}_spread_kind"] = "p95"
    else:
        out[f"{prefix}_p95"] = None
        out[f"{prefix}_spread_kind"] = ("single run, no spread" if n == 1
                                        else f"min-max (n={n} < {P95_MIN_N}, p95 not reported)")
    return out


def level_nominal_speed(level, meta):
    for k in ("pacing_tok_s", "R_tok_s", "speed_tok_s"):
        v = meta.get(k)
        if isinstance(v, (int, float)) and v > 0:
            return float(v)
    s = str(level).lower().replace("tok/s", "").replace("tps", "").replace("_", "").strip()
    try:
        return float(s)
    except ValueError:
        return None


def is_run_dir(d):
    return os.path.isfile(os.path.join(d, "meta.json")) and (
        os.path.isfile(os.path.join(d, "timing.jsonl")) or os.path.isfile(os.path.join(d, "summary.json")))


def discover(roots):
    found = []
    for root in roots:
        root = os.path.abspath(root)
        if is_run_dir(root):
            found.append(root)
            continue
        for dp, dns, _ in os.walk(root):
            dns.sort()
            if is_run_dir(dp):
                found.append(dp)
                dns[:] = []  # a run dir's subdirs are not runs
    return sorted(set(found))


# ----------------------------------------------------------------------------- per run
def analyze_run(d):
    meta = _read_json(os.path.join(d, "meta.json")) or {}
    summ = _read_json(os.path.join(d, "summary.json")) or {}
    timing = os.path.join(d, "timing.jsonl")
    src = ["meta.json"]
    notes = []
    row = {"source_run_dir": d,
           "synthetic": bool(meta.get("synthetic", False)),
           "task_id": meta.get("task_id") or summ.get("task_id"),
           "arm": meta.get("arm", "baseline"),
           "level": str(meta.get("level") or meta.get("pacing") or summ.get("pacing") or "unknown"),
           "repeat": str(meta.get("repeat", "1")),
           "mode": meta.get("mode"),
           "model": meta.get("model") or summ.get("model"),
           "pi_version": meta.get("pi_version") or summ.get("pi_version"),
           "date_utc": meta.get("date_utc") or summ.get("date_utc"),
           "diverged": meta.get("diverged")}
    if os.path.isfile(timing):
        res = BK.analyze(BK.load_events(timing))
        s, turns = res["summary"], res["turns"]
        ok = [t for t in turns if not t["rate_limited"]]
        src.append("timing.jsonl")
        bt = {k: s["bucket_totals_ms"][k] / 1000.0 for k in BUCKETS}
        row.update({
            "turns": s["n_turns"], "rate_limited_turns": s["n_rate_limited_turns"],
            "llm_requests": s["n_requests"], "tool_calls": s["n_tool_calls"],
            "input_tokens": s["input_tokens"],
            "cache_read_tokens": sum(t["cache_read_tokens"] for t in turns),
            "output_tokens": s["output_tokens"],
            "output_tokens_ok_turns": sum(t["output_tokens"] for t in ok),
            "spend_usd": s["cost_usd"],
            "rate_limit_wait_s": s["rate_limit_wait_ms"] / 1000.0,
            "between_turn_gap_s": s["between_turn_gap_ms"] / 1000.0,
            "e2e_wall_s": (s["agent_span_ms"] / 1000.0) if s["agent_span_ms"] is not None else None,
        })
    elif summ:
        src.append("summary.json")
        notes.append("no timing.jsonl: buckets/tokens from summary.json")
        bt = {k: (summ.get("bucket_totals_ms") or {}).get(k, float("nan")) / 1000.0 for k in BUCKETS}
        span = summ.get("agent_span_s")
        row.update({
            "turns": summ.get("turns"), "rate_limited_turns": summ.get("n_rate_limited_turns"),
            "llm_requests": summ.get("llm_requests"), "tool_calls": summ.get("tool_calls"),
            "input_tokens": summ.get("input_tokens"), "cache_read_tokens": summ.get("cache_read_tokens"),
            "output_tokens": summ.get("output_tokens"), "output_tokens_ok_turns": summ.get("output_tokens"),
            "spend_usd": summ.get("api_spend_usd"),
            "rate_limit_wait_s": (summ.get("rate_limit_wait_ms") or 0) / 1000.0,
            "between_turn_gap_s": (summ.get("between_turn_gap_ms") or 0) / 1000.0,
            "e2e_wall_s": span,
        })
    else:
        raise ValueError(f"{d}: neither timing.jsonl nor summary.json")
    if row["e2e_wall_s"] is None and summ.get("agent_span_s") is not None:
        row["e2e_wall_s"] = summ["agent_span_s"]; notes.append("e2e from summary.json agent_span_s")
    row["e2e_wall_net_s"] = (row["e2e_wall_s"] - row["rate_limit_wait_s"]) if row["e2e_wall_s"] is not None else None
    for k in BUCKETS:
        row[f"bucket_{k}_s"] = bt[k]
    net = sum(bt.values())
    row["bucket_sum_s"] = net
    for k in BUCKETS:
        row[f"share_{k}"] = bt[k] / net if net > 0 else None
    row["nongen_s"] = net - bt["generation"]
    row["share_nongen"] = row["nongen_s"] / net if net > 0 else None
    # speed
    nominal = level_nominal_speed(row["level"], meta)
    measured = (row["output_tokens_ok_turns"] / bt["generation"]) if bt["generation"] > 0 and row["output_tokens_ok_turns"] else None
    row["speed_tok_s_nominal"] = nominal
    row["speed_tok_s_measured"] = measured
    if nominal is not None:
        row["speed_tok_s"], row["speed_source"] = nominal, "nominal pacing R"
    else:
        row["speed_tok_s"], row["speed_source"] = measured, "measured output_tokens/generation_s"
    # pass / fail (RR-004b)
    tp, tps = summ.get("task_pass"), "summary.json:task_pass"
    if tp is None:
        rw = os.path.join(d, "verifier", "reward.txt")
        if os.path.isfile(rw):
            try:
                tp = float(open(rw).read().strip()) > 0; tps = "verifier/reward.txt"
            except ValueError:
                tp = None
    row["task_pass"] = tp
    row["task_pass_source"] = tps if tp is not None else "missing"
    if os.path.isfile(os.path.join(d, "summary.json")) and "summary.json" not in src:
        src.append("summary.json")
    row["agent_timed_out"] = summ.get("agent_timed_out")
    if row["agent_timed_out"]:
        notes.append("agent timed out: e2e wall-clock is right-censored at the agent timeout")
    row["source_files"] = ";".join(src)
    row["notes"] = "; ".join(notes)
    return row


# ----------------------------------------------------------------------------- aggregates
AGG_METRICS = ["e2e_wall_s", "e2e_wall_net_s", "rate_limit_wait_s", "turns", "llm_requests",
               "input_tokens", "cache_read_tokens", "output_tokens", "spend_usd",
               "bucket_sum_s", "nongen_s", "speed_tok_s"] + \
              [f"bucket_{k}_s" for k in BUCKETS] + [f"share_{k}" for k in BUCKETS] + ["share_nongen"]


def group(rows, keys):
    g = {}
    for r in rows:
        g.setdefault(tuple(r[k] for k in keys), []).append(r)
    return g


def _lvl_sort(v):
    try:
        return (0, float(v))
    except ValueError:
        return (1, 0.0)


def aggregate(rows):
    out = []
    for (task, arm, level), rs in sorted(group(rows, ("task_id", "arm", "level")).items(),
                                         key=lambda kv: (kv[0][0], kv[0][1], _lvl_sort(kv[0][2]))):
        a = {"task_id": task, "arm": arm, "level": level,
             "achieved_repeats": len(rs), "planned_repeats": 3,
             "repeats": ";".join(sorted(r["repeat"] for r in rs)),
             "n_pass": sum(1 for r in rs if r["task_pass"] is True),
             "n_fail": sum(1 for r in rs if r["task_pass"] is False),
             "n_pass_unknown": sum(1 for r in rs if r["task_pass"] is None),
             "n_censored": sum(1 for r in rs if r["agent_timed_out"]),
             "synthetic": any(r["synthetic"] for r in rs)}
        for m in AGG_METRICS:
            a.update(spread_stats([r[m] for r in rs], m))
        a["source_run_dirs"] = ";".join(sorted(r["source_run_dir"] for r in rs))
        out.append(a)
    return out


# ----------------------------------------------------------------------------- paired fix vs baseline
def paired(rows, baseline_arm="baseline", metric="e2e_wall_net_s"):
    out = []
    by = group(rows, ("task_id", "level"))
    for (task, level), rs in sorted(by.items(), key=lambda kv: (kv[0][0], _lvl_sort(kv[0][1]))):
        base = {r["repeat"]: r for r in rs if r["arm"] == baseline_arm}
        arms = sorted({r["arm"] for r in rs} - {baseline_arm})
        for arm in arms:
            fix = {r["repeat"]: r for r in rs if r["arm"] == arm}
            if not base:
                continue
            reps = sorted(set(base) & set(fix))
            diffs = [fix[k][metric] - base[k][metric] for k in reps]
            spd = [base[k][metric] / fix[k][metric] for k in reps if fix[k][metric]]
            mb = statistics.median([r[metric] for r in base.values()])
            mf = statistics.median([r[metric] for r in fix.values()])
            o = {"task_id": task, "level": level, "baseline_arm": baseline_arm, "fix_arm": arm,
                 "metric": metric, "n_baseline": len(base), "n_fix": len(fix), "n_pairs": len(reps),
                 "pairing": "by repeat index",
                 "median_baseline_s": mb, "median_fix_s": mf,
                 "diff_of_medians_s": mf - mb, "speedup_of_medians": (mb / mf) if mf else None,
                 "baseline_pass": sum(1 for r in base.values() if r["task_pass"] is True),
                 "fix_pass": sum(1 for r in fix.values() if r["task_pass"] is True),
                 "synthetic": any(r["synthetic"] for r in rs)}
            o.update(spread_stats(diffs, "paired_diff_s"))
            o.update(spread_stats(spd, "paired_speedup"))
            o["source_run_dirs"] = ";".join(sorted([base[k]["source_run_dir"] for k in base] +
                                                   [fix[k]["source_run_dir"] for k in fix]))
            out.append(o)
    return out


# ----------------------------------------------------------------------------- Amdahl time model
def fit_time_model(rows):
    out = []
    for (task, arm), rs in sorted(group(rows, ("task_id", "arm")).items()):
        rs = [r for r in rs if r["speed_tok_s"] and r["bucket_generation_s"] is not None]
        if not rs:
            continue
        xs = [1.0 / r["speed_tok_s"] for r in rs]
        a = sum(r["bucket_generation_s"] * x for r, x in zip(rs, xs)) / sum(x * x for x in xs)
        b = statistics.mean(r["nongen_s"] for r in rs)
        pred = a / b if b > 0 else None
        # per-level medians
        lv = []
        for level, lrs in group(rs, ("level",)).items():
            lv.append({"level": level[0],
                       "speed": statistics.median(r["speed_tok_s"] for r in lrs),
                       "gen": statistics.median(r["bucket_generation_s"] for r in lrs),
                       "nongen": statistics.median(r["nongen_s"] for r in lrs),
                       "total": statistics.median(r["bucket_sum_s"] for r in lrs), "n": len(lrs)})
        lv.sort(key=lambda d: d["speed"])
        speeds = [d["speed"] for d in lv]
        meas, status = None, None
        if len(lv) < 2:
            status = f"not determinable: only {len(lv)} speed level tested"
        else:
            ratios = [d["gen"] / d["nongen"] if d["nongen"] > 0 else float("inf") for d in lv]
            for d0, d1, r0, r1 in zip(lv, lv[1:], ratios, ratios[1:]):
                if r0 > 0 and r1 > 0 and (r0 - 1.0) * (r1 - 1.0) <= 0 and r0 != r1:
                    l0, l1 = math.log(d0["speed"]), math.log(d1["speed"])
                    g0, g1 = math.log(r0), math.log(r1)
                    meas = math.exp(l0 + (0.0 - g0) * (l1 - l0) / (g1 - g0))
                    status = f"measured: bracketed by {d0['level']} and {d1['level']}"
                    break
            if meas is None:
                if all(r < 1 for r in ratios):
                    status = f"absent in tested range: generation < non-generation at all tested speeds (crossover below {min(speeds):.4g} tok/s)"
                else:
                    status = f"absent in tested range: generation > non-generation at all tested speeds (crossover above {max(speeds):.4g} tok/s)"
        # secondary: OLS of total bucket time on 1/s (needs >= 2 distinct speeds)
        ols = None
        if len(set(xs)) >= 2:
            mx, my = statistics.mean(xs), statistics.mean(r["bucket_sum_s"] for r in rs)
            sxx = sum((x - mx) ** 2 for x in xs)
            a2 = sum((x - mx) * (r["bucket_sum_s"] - my) for r, x in zip(rs, xs)) / sxx
            b2 = my - a2 * mx
            ols = {"a_tok": a2, "b_s": b2, "crossover_tok_s": (a2 / b2) if b2 > 0 and a2 > 0 else None}
        resid = [abs(a / d["speed"] + b - d["total"]) / d["total"] * 100 for d in lv if d["total"] > 0]
        o = {"task_id": task, "arm": arm, "n_runs": len(rs), "n_levels": len(lv),
             "levels_tested": ";".join(f"{d['level']}@{d['speed']:.4g}" for d in lv),
             "fit_a_tok": a, "fit_b_nongen_s": b,
             "predicted_crossover_tok_s": pred,
             "measured_crossover_tok_s": meas, "measured_crossover_status": status,
             "discrepancy_pct": ((pred - meas) / meas * 100) if (pred and meas) else None,
             "max_level_fit_residual_pct": max(resid) if resid else None,
             "ols_total_a_tok": ols["a_tok"] if ols else None,
             "ols_total_b_s": ols["b_s"] if ols else None,
             "ols_total_crossover_tok_s": ols["crossover_tok_s"] if ols else None,
             "synthetic": any(r["synthetic"] for r in rs),
             "source_run_dirs": ";".join(sorted(r["source_run_dir"] for r in rs)),
             "level_medians": lv}
        out.append(o)
    return out


# ----------------------------------------------------------------------------- io
def write_csv(rows, path):
    rows = list(rows)
    keys = []
    for r in rows:
        for k in r:
            if k not in keys and not isinstance(r[k], (list, dict)):
                keys.append(k)
    with open(path, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=keys, extrasaction="ignore")
        w.writeheader()
        for r in rows:
            w.writerow({k: r.get(k) for k in keys})


def dump(obj, path):
    with open(path, "w") as f:
        json.dump(obj, f, indent=2, default=str)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--runs", nargs="+", required=True, help="run dirs or roots to search")
    ap.add_argument("--out", required=True)
    ap.add_argument("--baseline-arm", default="baseline")
    a = ap.parse_args(argv)
    os.makedirs(a.out, exist_ok=True)
    dirs = discover(a.runs)
    rows, errs = [], []
    jl = os.path.join(a.out, "runs.jsonl")
    open(jl, "w").close()
    for d in dirs:  # checkpoint each run row as it is computed
        try:
            r = analyze_run(d)
        except Exception as e:  # keep going; record failure
            errs.append({"source_run_dir": d, "error": repr(e)})
            continue
        rows.append(r)
        with open(jl, "a") as f:
            f.write(json.dumps(r, default=str) + "\n")
    write_csv(rows, os.path.join(a.out, "runs.csv"))
    ag = aggregate(rows); write_csv(ag, os.path.join(a.out, "aggregates.csv")); dump(ag, os.path.join(a.out, "aggregates.json"))
    pr = paired(rows, a.baseline_arm); write_csv(pr, os.path.join(a.out, "paired.csv")); dump(pr, os.path.join(a.out, "paired.json"))
    tm = fit_time_model(rows); write_csv(tm, os.path.join(a.out, "timemodel.csv")); dump(tm, os.path.join(a.out, "timemodel.json"))
    caveats = []
    if any(r["agent_timed_out"] for r in rows):
        caveats.append("some runs hit the agent timeout: their e2e wall-clock is right-censored")
    if not pr:
        caveats.append("no fix arm present: paired fix-vs-baseline table is empty")
    if any(r["synthetic"] for r in rows):
        caveats.append("SYNTHETIC rows present (meta.synthetic=true): not measured data")
    dump({"inputs": a.runs, "run_dirs": dirs, "n_runs": len(rows), "errors": errs,
          "buckets_py": BUCKETS_PY, "p95_min_n": P95_MIN_N, "primary_e2e_metric": "e2e_wall_net_s",
          "caveats": caveats, "definitions": __doc__}, os.path.join(a.out, "manifest.json"))
    print(json.dumps({"n_runs": len(rows), "errors": len(errs), "out": a.out}))
    return 0 if not errs else 2


if __name__ == "__main__":
    sys.exit(main())
