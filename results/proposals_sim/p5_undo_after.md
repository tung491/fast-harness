# Proposal 5 Simulation: Ask-Before vs. Undo-After

## 1. Container Snapshot/Rollback Microbenchmark
- Image: `alexgshaw/sanitize-git-repo:20251031` (workspace `/app`)
- `cp -al` hardlink snapshot: median **107.59 ms** (IQR 104.99–108.3 ms, n=10)
- `cp -al` hardlink rollback: median **134.9 ms** (IQR 134.24–138.87 ms, n=10)
- `docker commit` full-layer checkpoint: median **744.73 ms** (n=3)

## 2. Mutating Tool Call Frequency (30 baseline native runs)
- Total tool calls: 753 (221 mutating = 29.3%, 532 read-only)
- Median mutating calls/run: 8.0; mutating turns/run: 8.0

## 3. Counterfactual Sweep (no-timeout n=25 runs, Ask-Before per-call vs Undo-After)
| Speed | Base Median (s) | Undo Median (s) | d=1s Speedup | d=2s Speedup | d=5s Speedup | d=10s Speedup | d=15s Speedup |
|---|---:|---:|---:|---:|---:|---:|---:|
| 30 | 188.05 | 188.48 | 1.02x | 1.05x | 1.18x | 1.39x | 1.61x |
| 100 | 73.05 | 74.34 | 1.14x | 1.31x | 1.66x | 2.19x | 2.73x |
| 300 | 41.04 | 41.91 | 1.17x | 1.36x | 1.93x | 3.09x | 4.29x |
| 1000 | 26.13 | 26.99 | 1.26x | 1.58x | 2.70x | 4.55x | 6.40x |
| native | 25.85 | 26.71 | 1.27x | 1.57x | 2.67x | 4.54x | 6.41x |
