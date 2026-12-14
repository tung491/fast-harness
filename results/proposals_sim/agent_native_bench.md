# Local Systems Microbenchmarks: Tri-Property Sandbox & Agent-Native RPC

- **Host:** `macOS-27.0.1-arm64-arm-64bit-Mach-O` (`arm64`)
- **Workspace:** 250 files, 12.35 MiB logical (12.70 MiB physical)
- **APFS K=16 `df -k` data delta:** 0 KiB

## Benchmark A: K-Way Parallel Branching, Rollback & Disk Delta (5 trials)
| Substrate | K | Branch Create Med (ms) [IQR] | Rollback Med (ms) | Extra Physical Data (MiB) | Extra Unique Inodes |
|---|---:|---:|---:|---:|---:|
| Full Copy (`cp -R`) | 1 | 81.34 [9.82] | 103.95 | 12.70 | 250 |
| Full Copy (`cp -R`) | 2 | 180.58 [11.06] | 109.60 | 25.39 | 500 |
| Full Copy (`cp -R`) | 4 | 328.99 [32.02] | 99.58 | 50.78 | 1000 |
| Full Copy (`cp -R`) | 8 | 689.31 [44.94] | 101.92 | 101.56 | 2000 |
| Full Copy (`cp -R`) | 16 | 1286.59 [81.79] | 107.24 | 203.12 | 4000 |
| Hardlink (`os.link`) | 1 | 77.42 [0.55] | 0.66 | 0.00 | 0 |
| Hardlink (`os.link`) | 2 | 154.39 [0.77] | 0.65 | 0.00 | 0 |
| Hardlink (`os.link`) | 4 | 305.36 [1.27] | 0.68 | 0.00 | 0 |
| Hardlink (`os.link`) | 8 | 623.97 [4.67] | 0.68 | 0.00 | 0 |
| Hardlink (`os.link`) | 16 | 1252.12 [4.98] | 0.69 | 0.00 | 0 |
| APFS CoW (`cp -cR`) | 1 | 42.31 [0.73] | 62.24 | 0.00 | 250 |
| APFS CoW (`cp -cR`) | 2 | 79.72 [1.39] | 57.22 | 0.00 | 500 |
| APFS CoW (`cp -cR`) | 4 | 156.93 [1.04] | 58.12 | 0.00 | 1000 |
| APFS CoW (`cp -cR`) | 8 | 306.43 [3.01] | 57.56 | 0.00 | 2000 |
| APFS CoW (`cp -cR`) | 16 | 646.82 [64.29] | 58.92 | 0.00 | 4000 |

## Benchmark B: Human-Centric CLI vs. Agent-Native Persistent RPC (30 trials)
| Operation | Human CLI Med (ms) | Warm RPC Med (ms) | Speedup | CLI Bytes | RPC Bytes | Payload Reduction |
|---|---:|---:|---:|---:|---:|---:|
| `search` | 29.68 | 6.938 | 4.3x | 4665 | 320 | 93.1% |
| `read_stat` | 10.70 | 5.835 | 1.8x | 16559 | 15595 | 5.8% |
| `tree_list` | 9.65 | 4.535 | 2.1x | 38797 | 11914 | 69.3% |
