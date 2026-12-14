#!/usr/bin/env python3
"""Independent SC-002 check from raw timing.jsonl + buckets.csv: per turn, every bucket >= 0 and
generation+ttft_roundtrip+tool_execution+harness_overhead + rate_limit_wait == turn_end - turn_start (|err| <= 1 ms).
Usage: check_buckets.py <timing.jsonl> <buckets.csv> <out.json>"""
import csv, json, sys
tj, bc, out = sys.argv[1:4]
evs = [json.loads(l) for l in open(tj) if l.strip()]
evs.sort(key=lambda e: (e["t"], e.get("seq", 0)))
starts = [e["t"] for e in evs if e["type"] == "turn_start"]
ends = [e["t"] for e in evs if e["type"] == "turn_end"]
rows = list(csv.DictReader(open(bc)))
B = ["generation_ms", "ttft_roundtrip_ms", "tool_execution_ms", "harness_overhead_ms"]
res, ok = [], len(rows) > 0 and len(rows) == len(starts) == len(ends)
for i, r in enumerate(rows):
    raw_wall = (ends[i] - starts[i]) if i < len(ends) and i < len(starts) else None
    vals = {k: float(r[k]) for k in B}
    rl = float(r["rate_limit_wait_ms"])
    s = sum(vals.values())
    err = None if raw_wall is None else s + rl - raw_wall
    t_ok = all(v >= 0 for v in vals.values()) and rl >= 0 and err is not None and abs(err) <= 1.0
    ok = ok and t_ok
    res.append({"turn": i, "raw_turn_wall_ms": raw_wall, "rate_limit_wait_ms": rl, "bucket_sum_ms": s,
                "sum_plus_rl_minus_wall_ms": err, "min_bucket_ms": min(vals.values()), "pass": t_ok})
json.dump({"bucket_check_pass": bool(ok), "n_turns_csv": len(rows), "n_turn_start": len(starts),
           "n_turn_end": len(ends), "tolerance_ms": 1.0, "turns": res}, open(out, "w"), indent=2)
print("bucket_check_pass=" + str(bool(ok)).lower())
