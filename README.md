# Fast-Harness: Low-Latency Coding Agent for High-Speed Inference

**Track A: AI Agent Development** — Term Project for *Topics in CSE V*  
**Author:** Tung Son Do (Student ID: 2026110040)  
**Repository:** <https://github.com/tung491/fast-harness>  
**Term Paper:** [`paper_2027/Tung_Son_Do_term_project_trackA.pdf`](paper_2027/Tung_Son_Do_term_project_trackA.pdf)  
**Demo Script (5 min max):** [`paper_2027/demo_script.md`](paper_2027/demo_script.md)

---

## Overview

When coding LLMs accelerate from 30--50 tok/s to 1,000--2,000+ tok/s, inference ceases to be the bottleneck: across 300 baseline/fix Terminal-Bench 2.0 (TB2) sweeps, decoding drops from **87.2%** of the median turn at 30 tok/s to **10.8%** at native Cerebras speed (~1,750 tok/s), leaving **89.2%** of turn wall time outside generation.

**Fast-Harness** is a modular, zero-modification coding agent extension stack built over unmodified `@earendil-works/pi-coding-agent` (`pi` 1.7.0) that diagnoses and eliminates these human-centric OS, CLI, and protocol taxes while separating **model-transparent systems wins** (Tier 1) from **model-facing interfaces requiring co-training** (Tier 2).

### Four-Pillar Agent Design

| Pillar | Implemented Components | Key Files |
|---|---|---|
| **Roles** | Orchestrator (`pi` 1.7.0 + 8 lifecycle hooks), Persistent Execution Worker (P3/P6), Async & Speculative Coordinator (P2/P4), Output Gatekeeper (P7), Transport & Replay Proxy (P6), Sandbox Arbiter | [`experiments/optimizations/combined-tools-ext.ts`](experiments/optimizations/combined-tools-ext.ts), [`experiments/optimizations/container_daemon.py`](experiments/optimizations/container_daemon.py), [`experiments/proxy/proxy.mjs`](experiments/proxy/proxy.mjs) |
| **Tools** | Warm RPC wrappers (`read`, `write`, `edit`, `bash`), `warm_search`, `read_output`, non-blocking job tools (`bash_start`/`status`/`wait`/`kill`), forced `codemode`, and Tri-Property Sandbox primitives (`snap`, `fork`, `exec`, `diff`, `rollback`, `commit`) | [`experiments/optimizations/container_client.ts`](experiments/optimizations/container_client.ts), [`experiments/optimizations/async_jobs.ts`](experiments/optimizations/async_jobs.ts), [`experiments/optimizations/opt7-compact-ext.ts`](experiments/optimizations/opt7-compact-ext.ts) |
| **Memory** | 4 tiers: (1) working context + handle-backed output store (P7: 2,400 chars / 45 lines), (2) mtime/size RAM file cache + 5,000-file RAM index + persistent shell (P3), (3) 32-entry / 256 KiB speculative LRU cache (P4), (4) CoW/hardlink workspace snapshots & stateful KV prefix transport (P5/P6) | [`experiments/optimizations/container_daemon.py`](experiments/optimizations/container_daemon.py), [`experiments/optimizations/speculate_core.ts`](experiments/optimizations/speculate_core.ts), [`experiments/optimizations/opt7-compact-ext.ts`](experiments/optimizations/opt7-compact-ext.ts) |
| **Planning** | Reactive single-step (Baseline), optional/forced JS batching (Fix/P1), non-blocking async + steering (P2), streaming speculation (P4), and Undo-After / $K$-way branch-and-verify (P5 + Tri-Property Sandbox) | [`experiments/optimizations/opt1-codemode-ext.ts`](experiments/optimizations/opt1-codemode-ext.ts), [`experiments/optimizations/opt2-nonblocking-ext.ts`](experiments/optimizations/opt2-nonblocking-ext.ts), [`experiments/optimizations/opt4-speculate-ext.ts`](experiments/optimizations/opt4-speculate-ext.ts) |

---

## Repository Structure

```text
fast_harness/
├── README.md                              # Project documentation and reproduction guide
├── paper_2027/
│   ├── main.tex                           # Track A IEEEtran term paper source
│   ├── main.bib                           # Bibliography (38 references)
│   ├── Tung_Son_Do_term_project_trackA.pdf# Compiled Track A term paper PDF
│   └── demo_script.md                     # Timed <=5-minute demo script
├── experiments/
│   ├── package.json                       # Node dependencies (@earendil-works/pi-coding-agent 1.7.0)
│   ├── buckets.py                         # Four-bucket additive turn-latency decomposition
│   ├── mock_provider.mjs                  # Offline SSE mock LLM provider ($0 API cost)
│   ├── run_pi.sh                          # Standalone instrumented pi runner
│   ├── instrument/                        # pi timing extension (8 lifecycle hooks)
│   ├── proxy/                             # Record, paced-replay, and keep-alive HTTP proxy
│   ├── optimizations/                     # P1-P7 agent modules, local benchmarks, & tests
│   │   ├── container_daemon.py            # Persistent in-container NDJSON-RPC worker + RAM index
│   │   ├── container_client.ts            # TypeScript RPC client + POSIX sh fallback
│   │   ├── async_jobs.ts                  # P2 non-blocking bash (>3s auto-detach)
│   │   ├── speculate_core.ts              # P4 streaming RO speculation + prefetch LRU cache
│   │   ├── opt1-codemode-ext.ts           # P1 forced codemode extension
│   │   ├── opt2-nonblocking-ext.ts        # P2 extension wrapper
│   │   ├── opt3-warm-ext.ts               # P3 warm daemon + warm_search extension
│   │   ├── opt4-speculate-ext.ts          # P4 speculation extension
│   │   ├── opt6-protocol-ext.ts           # P6 single-connection RPC extension
│   │   ├── opt7-compact-ext.ts            # P7 head/tail/diagnostic compaction + read_output
│   │   ├── combined-tools-ext.ts          # Combined stack extension
│   │   ├── bench_agent_native_sandbox.py  # Local Benchmark A (K-way CoW) & Benchmark B (RPC vs CLI)
│   │   ├── sim_p5_undo.py                 # P5 Undo-After counterfactual simulator
│   │   ├── sim_p6_protocol.py             # P6 colocation & delta-KV simulator
│   │   ├── test_optimizations.py          # Python + Node/jiti integration unit tests
│   │   ├── test_proxy_keepalive.mjs       # Local keep-alive socket-reuse integration test
│   │   ├── test_container_daemon.mjs      # Docker container daemon integration test
│   │   └── run_mock_smoke.mjs             # 7-arm $0-cost offline Docker E2E smoke runner
│   ├── tb2/                               # Terminal-Bench 2.0 task driver & active timeout guard
│   ├── tests/                             # Four-bucket unit tests (test_buckets.py)
│   └── analysis/                          # Statistical & bucket aggregation scripts
├── results/                               # Aggregated JSON/CSV/Markdown experimental outputs
├── figures/                               # Paper figures (PDF/PNG)
└── scripts/plots/                         # Reproducible figure-generation scripts
```

---

## Prerequisites

- **Python 3** (3.10+ stdlib; tested on Python 3.14)
- **Node.js** (v20+ / v26.3.0) and **npm**
- **Optional (only for container tests & TB2 runs):** Docker (e.g., Colima on macOS)
- **Optional (only for live cloud LLM runs):** An OpenRouter API key in `.env` (`OPENROUTER_API_KEY=...`). **No API key or GPU is required** to run all unit tests, proxy keep-alive verification, and local RPC/sandbox microbenchmarks.

### Install Node Dependencies

```bash
cd experiments
npm install
cd ..
```

---

## How to Run & Verify (Zero API Cost)

### 1. Run Offline Unit & Extension Tests ($0 API Cost, No Docker)

Verify the four-bucket timing closure invariants (`test_buckets.py`, 6 tests) and the persistent NDJSON-RPC daemon + all 11 TypeScript optimization modules (`test_optimizations.py`, 2 integration suites):

```bash
python3 -I -m unittest discover -s experiments/tests -v
python3 -I -m unittest discover -s experiments/optimizations -v
```

### 2. Verify HTTP Keep-Alive Socket Reuse ($0 API Cost, No Docker)

Spawns a local `mock_provider.mjs` server and `proxy.mjs` in keep-alive mode, asserting fresh connection on request 1 and persistent socket reuse on requests 2 and 3:

```bash
node experiments/optimizations/test_proxy_keepalive.mjs
```

Expected output: `PROXY_KEEPALIVE_OK { r1_reused: false, r2_reused: true, r3_reused: true }`.

### 3. Run Local Agent-Native RPC & Tri-Property Sandbox Benchmarks ($0 API Cost)

Runs **Benchmark A** ($K \in \{1, 2, 4, 8, 16\}$ parallel branching across Full Copy `cp -R`, Hardlinks `os.link`, and APFS CoW `cp -cR`) and **Benchmark B** (human CLI `sh -c` vs. warm NDJSON-RPC across 30 trials on a synthetic 250-file repository):

```bash
python3 experiments/optimizations/bench_agent_native_sandbox.py
```

Outputs are written to `results/proposals_sim/agent_native_bench.json` and `results/proposals_sim/agent_native_bench.md` (note: APFS `cp -cR` requires macOS APFS; on Linux, Full Copy and Hardlink benchmarks run normally).

### 4. Run Offline Mock Agent End-to-End Smoke Suite (Requires Docker, $0 API Cost)

If Docker/Colima is running, you can run the full 7-arm offline end-to-end smoke suite against a real `sqlite-with-gcov` container using `mock_provider.mjs`:

```bash
node experiments/optimizations/test_container_daemon.mjs
node experiments/optimizations/run_mock_smoke.mjs
```

`run_mock_smoke.mjs` verifies zero-error exit, 0.0 ms bucket closure, forced `codemode` schema filtering (P1/Combined), `>3s` async auto-detachment (P2), single-`exec` daemon reuse (P3/P6), streaming read-only speculation hits (P4), and handle-backed output compaction (P7).

### 5. Live Terminal-Bench 2.0 Execution (Optional, Requires API Key & Docker)

To reproduce live runs against OpenRouter (`openai/gpt-oss-120b` pinned to `cerebras/fp16`):

```bash
# Create .env in repository root with: OPENROUTER_API_KEY=your_key_here
FH_OPT=opt3_warm bash experiments/tb2/run_task.sh record extract-elf /tmp/fh_out
```

Supported `FH_OPT` arms: `baseline`, `fix`, `opt1_codemode`, `opt2_nonblocking`, `opt3_warm`, `opt4_speculate`, `opt6_protocol`, `opt7_compact`, and `opt_all`.
