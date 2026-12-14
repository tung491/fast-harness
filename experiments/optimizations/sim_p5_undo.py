#!/usr/bin/env python3
"""Proposal 5 Simulation: Ask-Before human approval delay vs Undo-After sandbox snapshot/rollback.

1. Microbenchmarks real workspace snapshot & rollback latency inside a TB2 Docker container
   (10 trials on alexgshaw/sanitize-git-repo:20251031).
2. Runs a counterfactual sweep across all 30 baseline runs x 5 decode speeds (30, 100, 300, 1000, native)
   classifying every tool call as read-only vs mutating and computing wall-clock and speedup for
   Ask-Before (d in {1,2,5,10,15} s) vs Undo-After.

Outputs: results/proposals_sim/p5_undo_after.json and .md
"""
import csv
import json
import os
import re
import statistics
import subprocess
import time

ROOT = "/Users/tung491/orca/projects/fast_harness"
OUT_DIR = os.path.join(ROOT, "results", "proposals_sim")
os.makedirs(OUT_DIR, exist_ok=True)

MUTATING_RE = re.compile(
    r"(?:^|[;&|(\s])("
    r"rm|mv|cp|mkdir|rmdir|touch|chmod|chown|chgrp|ln|install|truncate|"
    r"tee|dd|sed\s+-i|perl\s+-i|python[0-9.]*\s+-c|patch|"
    r"git\s+(?:add|commit|checkout|reset|clean|rebase|merge|apply|stash|rm|mv)|"
    r"apt|apt-get|dpkg|pip|pip3|npm|yarn|pnpm|make|cmake|ninja|cargo|gcc|g\+\+|"
    r"tar|unzip|gunzip|gzip|bzip2|xz|sqlite3"
    r")\b|(?:^|[^0-9])>{1,2}",
    re.IGNORECASE,
)


def is_mutating(tool_name: str, cmd: str) -> bool:
    if tool_name in ("write", "edit"):
        return True
    if tool_name == "read":
        return False
    return bool(MUTATING_RE.search(cmd or ""))


def benchmark_container_snapshot(n_trials: int = 10) -> dict:
    """Measure workspace snapshot (tar/hardlink) + rollback latency inside a TB2 container."""
    ctr = f"fh-p5-bench-{int(time.time())}"
    img = "alexgshaw/sanitize-git-repo:20251031"
    subprocess.run(
        ["docker", "run", "-d", "--name", ctr, "--platform", "linux/amd64", "--entrypoint", "sleep", img, "infinity"],
        check=True,
        stdout=subprocess.DEVNULL,
    )
    snap_ms = []
    roll_ms = []
    commit_ms = []
    try:
        # Warm container
        subprocess.run(["docker", "exec", ctr, "true"], check=True)
        for i in range(n_trials):
            snap_dir = f"/tmp/fh_snap_{i}"
            t0 = time.perf_counter()
            subprocess.run(
                ["docker", "exec", ctr, "sh", "-c", f"rm -rf {snap_dir} && cp -al /app {snap_dir}"],
                check=True,
            )
            t1 = time.perf_counter()
            snap_ms.append((t1 - t0) * 1000.0)

            # Mutate one file, then roll back via hardlink snapshot restore
            subprocess.run(
                ["docker", "exec", ctr, "sh", "-c", "echo dirty > /app/__fh_tmp_dirty && rm -f /app/__fh_tmp_dirty"],
                check=True,
            )
            t2 = time.perf_counter()
            subprocess.run(
                ["docker", "exec", ctr, "sh", "-c", f"rm -rf /app && cp -al {snap_dir} /app && rm -rf {snap_dir}"],
                check=True,
            )
            t3 = time.perf_counter()
            roll_ms.append((t3 - t2) * 1000.0)

        # Also measure 3 trials of docker commit for comparison
        for i in range(3):
            t0 = time.perf_counter()
            tag = f"fh-p5-commit-tmp:{i}"
            subprocess.run(["docker", "commit", ctr, tag], check=True, stdout=subprocess.DEVNULL)
            t1 = time.perf_counter()
            commit_ms.append((t1 - t0) * 1000.0)
            subprocess.run(["docker", "rmi", "-f", tag], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    finally:
        subprocess.run(["docker", "rm", "-f", ctr], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def stats(xs):
        s = sorted(xs)
        return {
            "n": len(s),
            "median_ms": round(statistics.median(s), 2),
            "p25_ms": round(s[len(s) // 4], 2),
            "p75_ms": round(s[(3 * len(s)) // 4], 2),
            "min_ms": round(min(s), 2),
            "max_ms": round(max(s), 2),
        }

    return {
        "image": img,
        "workspace": "/app",
        "hardlink_snapshot": stats(snap_ms),
        "hardlink_rollback": stats(roll_ms),
        "docker_commit": stats(commit_ms),
    }


def main():
    bench = benchmark_container_snapshot(10)
    snap_s = bench["hardlink_snapshot"]["median_ms"] / 1000.0

    # Classify baseline native tool calls
    tc_path = os.path.join(ROOT, "results", "baseline_native", "tool_calls.csv")
    run_mut_calls = {}
    run_mut_turns = {}
    total_calls = 0
    total_mut_calls = 0
    with open(tc_path, newline="", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            key = (row["task"], row["rep"])
            turn = int(row["turn"])
            mut = is_mutating(row["tool"], row.get("cmd", ""))
            total_calls += 1
            run_mut_calls.setdefault(key, 0)
            run_mut_turns.setdefault(key, set())
            if mut:
                total_mut_calls += 1
                run_mut_calls[key] += 1
                run_mut_turns[key].add(turn)

    rr_path = os.path.join(ROOT, "results", "final", "run_records.csv")
    runs = []
    with open(rr_path, newline="", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            if row["arm"] != "baseline" or row["valid"] != "True":
                continue
            key = (row["task_id"], row["rep"])
            runs.append(
                {
                    "level": row["level"],
                    "task_id": row["task_id"],
                    "rep": row["rep"],
                    "timed_out": row["agent_timed_out"] == "True",
                    "bucket_sum_s": float(row["bucket_sum_s"]),
                    "n_mut_calls": run_mut_calls.get(key, 0),
                    "n_mut_turns": len(run_mut_turns.get(key, set())),
                }
            )

    delays = [1, 2, 5, 10, 15]
    levels = ["30", "100", "300", "1000", "native"]
    sweep = {}
    for subset_name, pred in (("all_30", lambda r: True), ("no_timeout_25", lambda r: not r["timed_out"])):
        sub_out = {}
        for lv in levels:
            lv_runs = [r for r in runs if r["level"] == lv and pred(r)]
            base_med = statistics.median(r["bucket_sum_s"] for r in lv_runs)
            undo_walls = [r["bucket_sum_s"] + snap_s * r["n_mut_turns"] for r in lv_runs]
            undo_med = statistics.median(undo_walls)
            undo_tot = sum(undo_walls)
            base_tot = sum(r["bucket_sum_s"] for r in lv_runs)
            lv_rows = []
            for d in delays:
                ask_call_walls = [r["bucket_sum_s"] + d * r["n_mut_calls"] for r in lv_runs]
                ask_turn_walls = [r["bucket_sum_s"] + d * r["n_mut_turns"] for r in lv_runs]
                ask_call_med = statistics.median(ask_call_walls)
                ask_turn_med = statistics.median(ask_turn_walls)
                ask_call_tot = sum(ask_call_walls)
                ask_turn_tot = sum(ask_turn_walls)
                approval_call_tot = sum(d * r["n_mut_calls"] for r in lv_runs)
                approval_turn_tot = sum(d * r["n_mut_turns"] for r in lv_runs)
                lv_rows.append(
                    {
                        "delay_s": d,
                        "ask_per_call_median_s": round(ask_call_med, 2),
                        "ask_per_turn_median_s": round(ask_turn_med, 2),
                        "undo_median_s": round(undo_med, 2),
                        "speedup_median_per_call": round(ask_call_med / undo_med, 2),
                        "speedup_median_per_turn": round(ask_turn_med / undo_med, 2),
                        "approval_share_pooled_per_call": round(approval_call_tot / ask_call_tot, 4),
                        "approval_share_pooled_per_turn": round(approval_turn_tot / ask_turn_tot, 4),
                        "speedup_pooled_per_call": round(ask_call_tot / undo_tot, 2),
                        "speedup_pooled_per_turn": round(ask_turn_tot / undo_tot, 2),
                    }
                )
            sub_out[lv] = {
                "n_runs": len(lv_runs),
                "baseline_median_s": round(base_med, 2),
                "undo_median_s": round(undo_med, 2),
                "snapshot_overhead_pct_median": round((undo_med - base_med) / base_med * 100.0, 3),
                "baseline_pooled_s": round(base_tot, 2),
                "delays": lv_rows,
            }
        sweep[subset_name] = sub_out

    out = {
        "benchmark": bench,
        "tool_call_classification": {
            "total_calls_baseline_native": total_calls,
            "mutating_calls": total_mut_calls,
            "readonly_calls": total_calls - total_mut_calls,
            "mutating_fraction": round(total_mut_calls / total_calls, 4) if total_calls else 0,
            "median_mut_calls_per_run": statistics.median(
                r["n_mut_calls"] for r in runs if r["level"] == "native"
            ),
            "median_mut_turns_per_run": statistics.median(
                r["n_mut_turns"] for r in runs if r["level"] == "native"
            ),
        },
        "sweep": sweep,
    }
    json_path = os.path.join(OUT_DIR, "p5_undo_after.json")
    with open(json_path, "w") as f:
        json.dump(out, f, indent=2)

    lines = [
        "# Proposal 5 Simulation: Ask-Before vs. Undo-After",
        "",
        "## 1. Container Snapshot/Rollback Microbenchmark",
        f"- Image: `{bench['image']}` (workspace `{bench['workspace']}`)",
        f"- `cp -al` hardlink snapshot: median **{bench['hardlink_snapshot']['median_ms']} ms** (IQR {bench['hardlink_snapshot']['p25_ms']}–{bench['hardlink_snapshot']['p75_ms']} ms, n=10)",
        f"- `cp -al` hardlink rollback: median **{bench['hardlink_rollback']['median_ms']} ms** (IQR {bench['hardlink_rollback']['p25_ms']}–{bench['hardlink_rollback']['p75_ms']} ms, n=10)",
        f"- `docker commit` full-layer checkpoint: median **{bench['docker_commit']['median_ms']} ms** (n=3)",
        "",
        "## 2. Mutating Tool Call Frequency (30 baseline native runs)",
        f"- Total tool calls: {total_calls} ({total_mut_calls} mutating = {out['tool_call_classification']['mutating_fraction']*100:.1f}%, {total_calls - total_mut_calls} read-only)",
        f"- Median mutating calls/run: {out['tool_call_classification']['median_mut_calls_per_run']}; mutating turns/run: {out['tool_call_classification']['median_mut_turns_per_run']}",
        "",
        "## 3. Counterfactual Sweep (no-timeout n=25 runs, Ask-Before per-call vs Undo-After)",
        "| Speed | Base Median (s) | Undo Median (s) | d=1s Speedup | d=2s Speedup | d=5s Speedup | d=10s Speedup | d=15s Speedup |",
        "|---|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for lv in levels:
        d = sweep["no_timeout_25"][lv]
        sp = {x["delay_s"]: x["speedup_median_per_call"] for x in d["delays"]}
        lines.append(
            f"| {lv} | {d['baseline_median_s']:.2f} | {d['undo_median_s']:.2f} | "
            f"{sp[1]:.2f}x | {sp[2]:.2f}x | {sp[5]:.2f}x | {sp[10]:.2f}x | {sp[15]:.2f}x |"
        )
    md_path = os.path.join(OUT_DIR, "p5_undo_after.md")
    with open(md_path, "w") as f:
        f.write("\n".join(lines) + "\n")
    print(f"Wrote {json_path} and {md_path}")


if __name__ == "__main__":
    main()
