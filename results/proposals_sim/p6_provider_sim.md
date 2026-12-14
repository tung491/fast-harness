# Proposal 6 Provider-Side Simulation: Colocation & Delta-Append Prefill

## 1. Real Paced-Replay Colocation Sweep (1000 tok/s, 8 non-timed-out tasks, rep1)
| TTFT Target | Median Wall (s) | Median TTFT+RT (s) | Speedup vs Recorded | Bucket Check |
|---|---:|---:|---:|---|
| recorded ms | 23.28 | 9.65 | 1.000x | True |
| 200 ms | 16.99 | 3.30 | 1.370x | True |
| 100 ms | 15.37 | 1.67 | 1.515x | True |
| 50 ms | 14.69 | 0.86 | 1.585x | True |

## 2. Full-Corpus Counterfactual Model (no-timeout n=25, native speed)
- Baseline native median wall (n=25): **25.85 s**
- `ttft200_delta0x`: median **18.24 s** (1.417x median, 1.238x pooled)
- `ttft100_delta0x`: median **16.09 s** (1.606x median, 1.309x pooled)
- `ttft50_delta0x`: median **15.34 s** (1.685x median, 1.347x pooled)
- `ttft50_delta1x`: median **15.14 s** (1.707x median, 1.361x pooled)
- `ttft50_delta5x`: median **14.74 s** (1.753x median, 1.379x pooled)
