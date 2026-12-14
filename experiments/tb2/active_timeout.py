#!/usr/bin/env python3
"""Agent timeout watchdog for run_task.sh (FH_TIMEOUT_POLICY=active).

active time = wall-clock since start - logged rate-limit wait, where rate-limit wait is the union-free sum of
[rate_limit_wait_start, rate_limit_wait_end] intervals in PI_TIMING_LOG (an open interval counts up to now;
rate-limit-ext.ts v3 writes the start before it sleeps). When active time exceeds --limit seconds, the child's
process group gets SIGTERM, then SIGKILL after --kill-after s, and the watchdog exits 124 (same code as
coreutils timeout, so run_task.sh's handling is unchanged). Otherwise it exits with the child's code.
Usage: active_timeout.py --limit S --timing FILE --report FILE [--kill-after 15] -- cmd args...
Never prints the environment (it carries the API key to the child).
"""
import argparse, json, os, signal, subprocess, sys, time

ap = argparse.ArgumentParser()
ap.add_argument("--limit", type=float, required=True)
ap.add_argument("--timing", required=True)
ap.add_argument("--report", required=True)
ap.add_argument("--kill-after", type=float, default=15.0)
ap.add_argument("cmd", nargs=argparse.REMAINDER)
a = ap.parse_args()
cmd = a.cmd[1:] if a.cmd and a.cmd[0] == "--" else a.cmd

def rl_wait_s(path, now):
    tot, open_t = 0.0, None
    try:
        with open(path) as f:
            for line in f:
                if "rate_limit_wait" not in line:
                    continue
                try:
                    o = json.loads(line)
                except Exception:
                    continue
                t = float(o.get("t", 0)) / 1000.0
                if o.get("type") == "rate_limit_wait_start" and open_t is None:
                    open_t = t
                elif o.get("type") == "rate_limit_wait_end" and open_t is not None:
                    tot += max(0.0, t - open_t); open_t = None
    except FileNotFoundError:
        pass
    if open_t is not None:
        tot += max(0.0, now - open_t)
    return tot

t0 = time.time()
p = subprocess.Popen(cmd, start_new_session=True)
timed_out, wait_s, active = False, 0.0, 0.0
while True:
    try:
        rc = p.wait(timeout=0.5); break
    except subprocess.TimeoutExpired:
        pass
    now = time.time(); wait_s = rl_wait_s(a.timing, now); active = (now - t0) - wait_s
    if active > a.limit:
        timed_out = True
        try: os.killpg(p.pid, signal.SIGTERM)
        except ProcessLookupError: pass
        try: p.wait(timeout=a.kill_after)
        except subprocess.TimeoutExpired:
            try: os.killpg(p.pid, signal.SIGKILL)
            except ProcessLookupError: pass
            p.wait()
        rc = 124; break
t1 = time.time(); wait_s = rl_wait_s(a.timing, t1)
json.dump({"policy": "active", "limit_s": a.limit, "wall_s": t1 - t0, "rate_limit_wait_s": wait_s,
           "active_s": (t1 - t0) - wait_s, "timed_out": timed_out, "exit_code": rc}, open(a.report, "w"), indent=2)
sys.exit(rc)
