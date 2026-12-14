#!/usr/bin/env python3
"""Per-turn four-bucket time partition for instrumented pi 1.7.0 runs (RR-001b, RR-009).

Input: timing.jsonl written by experiments/instrument/timing-ext.ts (one JSON event per line,
fields t = epoch ms float, seq, type, ...).

Per turn [turn_start, turn_end] every instant is assigned to exactly one label by priority:
  rate_limit_wait (logged separately, NOT one of the four buckets)
  > tool_execution     union of [tool_execution_start, tool_execution_end]
  > generation         [first_token, last_token] of each assistant message
  > ttft_roundtrip     [before_provider_request, first_token] + [last_token, assistant message_end]
                       (no streamed token: [before_provider_request, assistant message_end])
  > harness_overhead   remainder (everything else inside the turn)
Hence generation + ttft_roundtrip + tool_execution + harness_overhead == turn_wall - rate_limit_wait,
all >= 0, by construction; the code asserts it anyway.

Turns with any HTTP 429 response are flagged rate_limited and their whole wall-clock is counted as
rate-limit wait (excluded from the bucket tables). Gaps between a rate-limited turn's end and the next
turn_start (pi agent-level retry backoff) are also counted as rate-limit wait at run level.

Usage: python3 buckets.py <timing.jsonl> [--csv out.csv] [--json out.json]
"""
from __future__ import annotations

import argparse
import csv
import json
import sys
from typing import Iterable

BUCKETS = ("generation", "ttft_roundtrip", "tool_execution", "harness_overhead")
PRIORITY = ("rate_limit_wait", "tool_execution", "generation", "ttft_roundtrip")  # high -> low
EPS = 1e-6


def load_events(path: str) -> list[dict]:
    evs = []
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                evs.append(json.loads(line))
    evs.sort(key=lambda e: (e["t"], e.get("seq", 0)))
    return evs


def _clip(iv, lo, hi):
    a, b = max(iv[0], lo), min(iv[1], hi)
    return (a, b) if b > a else None


def partition(lo: float, hi: float, intervals: dict[str, list[tuple[float, float]]]) -> dict[str, float]:
    """Sweep-line: assign each elementary segment of [lo,hi] to the highest-priority active label."""
    pts = {lo, hi}
    clipped: dict[str, list[tuple[float, float]]] = {}
    for lab, ivs in intervals.items():
        cs = [c for c in (_clip(iv, lo, hi) for iv in ivs) if c]
        clipped[lab] = cs
        for a, b in cs:
            pts.add(a)
            pts.add(b)
    xs = sorted(pts)
    out = {k: 0.0 for k in PRIORITY}
    out["harness_overhead"] = 0.0
    for a, b in zip(xs, xs[1:]):
        mid = (a + b) / 2.0
        lab = "harness_overhead"
        for cand in PRIORITY:
            if any(s <= mid < e for s, e in clipped.get(cand, ())):
                lab = cand
                break
        out[lab] += b - a
    return out


def split_turns(evs: list[dict]) -> list[list[dict]]:
    turns, cur = [], None
    for e in evs:
        if e["type"] == "turn_start":
            cur = [e]
        elif cur is not None:
            cur.append(e)
            if e["type"] == "turn_end":
                turns.append(cur)
                cur = None
    return turns


def turn_intervals(tev: list[dict]) -> tuple[dict[str, list], dict]:
    iv = {k: [] for k in PRIORITY}
    info = {"n_requests": 0, "n_tools": 0, "tool_names": [], "statuses": [], "input_tokens": 0,
            "output_tokens": 0, "cache_read_tokens": 0, "cost": 0.0, "rate_limited": False,
            "n_assistant_msgs": 0}
    hi = tev[-1]["t"]
    req_t = first = last = None
    in_asst = False
    tool_open: dict[str, float] = {}
    rl_open = None
    for e in tev:
        ty, t = e["type"], e["t"]
        if ty == "rate_limit_wait_start":
            rl_open = t
        elif ty == "rate_limit_wait_end" and rl_open is not None:
            iv["rate_limit_wait"].append((rl_open, t)); rl_open = None
        elif ty == "before_provider_request":
            req_t = t; info["n_requests"] += 1
        elif ty == "after_provider_response":
            st = e.get("status"); info["statuses"].append(st)
            if st == 429:
                info["rate_limited"] = True
        elif ty == "message_start" and e.get("role") == "assistant":
            in_asst, first, last = True, None, None
        elif ty == "first_token" and in_asst:
            first = t
        elif ty == "last_token" and in_asst:
            last = t
        elif ty == "message_end" and e.get("role") == "assistant" and in_asst:
            info["n_assistant_msgs"] += 1
            u = e.get("usage") or {}
            info["input_tokens"] += u.get("input") or 0
            info["output_tokens"] += u.get("output") or 0
            info["cache_read_tokens"] += u.get("cacheRead") or 0
            info["cost"] += u.get("cost") or 0.0
            if req_t is not None:
                if first is not None:
                    iv["ttft_roundtrip"].append((req_t, first))
                    l2 = last if last is not None else first
                    iv["generation"].append((first, l2))
                    iv["ttft_roundtrip"].append((l2, t))
                else:
                    iv["ttft_roundtrip"].append((req_t, t))
            in_asst, req_t = False, None
        elif ty == "tool_execution_start":
            tool_open[e.get("toolCallId") or f"_{e.get('seq')}"] = t
            info["n_tools"] += 1; info["tool_names"].append(e.get("toolName"))
        elif ty == "tool_execution_end":
            k = e.get("toolCallId") or ""
            s = tool_open.pop(k, None)
            if s is not None:
                iv["tool_execution"].append((s, t))
    for s in tool_open.values():  # unterminated tool: close at turn end
        iv["tool_execution"].append((s, hi))
    if rl_open is not None:
        iv["rate_limit_wait"].append((rl_open, hi))
    return iv, info


def analyze(evs: list[dict]) -> dict:
    rows = []
    turns = split_turns(evs)
    for i, tev in enumerate(turns):
        lo, hi = tev[0]["t"], tev[-1]["t"]
        wall = hi - lo
        iv, info = turn_intervals(tev)
        if info["rate_limited"]:
            iv = {"rate_limit_wait": [(lo, hi)]}
        part = partition(lo, hi, iv)
        rl = part["rate_limit_wait"]
        b = {k: part[k] for k in BUCKETS}
        net = wall - rl
        assert all(v >= -EPS for v in b.values()), f"negative bucket in turn {i}: {b}"
        assert abs(sum(b.values()) - net) <= 1e-6 * max(1.0, wall), f"buckets do not sum in turn {i}"
        assert rl >= -EPS and rl <= wall + EPS
        rows.append({"turn": i, "turnIndex": tev[0].get("turnIndex"), "t_start": lo, "t_end": hi,
                     "turn_wall_ms": wall, "rate_limit_wait_ms": rl, "turn_net_ms": net,
                     **{f"{k}_ms": v for k, v in b.items()},
                     "rate_limited": info["rate_limited"], "n_requests": info["n_requests"],
                     "n_tools": info["n_tools"], "tool_names": "|".join(str(x) for x in info["tool_names"]),
                     "http_statuses": "|".join(str(x) for x in info["statuses"]),
                     "input_tokens": info["input_tokens"], "output_tokens": info["output_tokens"],
                     "cache_read_tokens": info["cache_read_tokens"], "cost_usd": info["cost"]})
    # run level
    gaps_rl = gaps_other = 0.0
    for a, b2 in zip(rows, rows[1:]):
        g = b2["t_start"] - a["t_end"]
        if a["rate_limited"]:
            gaps_rl += g
        else:
            gaps_other += g
    ok_rows = [r for r in rows if not r["rate_limited"]]
    tot = {k: sum(r[f"{k}_ms"] for r in ok_rows) for k in BUCKETS}
    net_tot = sum(r["turn_net_ms"] for r in ok_rows)
    agent_s = [e["t"] for e in evs if e["type"] == "agent_start"]
    agent_e = [e["t"] for e in evs if e["type"] in ("agent_end", "agent_settled")]
    summary = {
        "n_turns": len(rows), "n_rate_limited_turns": len(rows) - len(ok_rows),
        "n_requests": sum(r["n_requests"] for r in rows),
        "n_tool_calls": sum(r["n_tools"] for r in rows),
        "input_tokens": sum(r["input_tokens"] for r in rows),
        "output_tokens": sum(r["output_tokens"] for r in rows),
        "cost_usd": sum(r["cost_usd"] for r in rows),
        "sum_turn_net_ms": net_tot,
        "bucket_totals_ms": tot,
        "bucket_share": {k: (v / net_tot if net_tot > 0 else None) for k, v in tot.items()},
        "rate_limit_wait_ms": sum(r["rate_limit_wait_ms"] for r in rows) + gaps_rl,
        "between_turn_gap_ms": gaps_other,
        "agent_span_ms": (max(agent_e) - min(agent_s)) if agent_s and agent_e else None,
        "event_types_seen": sorted({e["type"] for e in evs}),
    }
    return {"turns": rows, "summary": summary}


def write_csv(rows: Iterable[dict], path: str) -> None:
    rows = list(rows)
    if not rows:
        open(path, "w").close(); return
    with open(path, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        w.writeheader(); w.writerows(rows)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("timing")
    ap.add_argument("--csv")
    ap.add_argument("--json")
    a = ap.parse_args(argv)
    res = analyze(load_events(a.timing))
    if a.csv:
        write_csv(res["turns"], a.csv)
    if a.json:
        with open(a.json, "w") as f:
            json.dump(res, f, indent=2)
    json.dump(res["summary"], sys.stdout, indent=2); print()
    return 0


if __name__ == "__main__":
    sys.exit(main())
