# Fast-Harness 5-Minute Demo Script (Track A)

**Target length:** 4:30–5:00 (strictly under 5:00 max)  
**Setup before recording:**
- Terminal open in `/Users/tung491/orca/projects/fast_harness` (font size 16–18 pt)
- Browser/PDF viewer open on `paper_2027/Tung_Son_Do_term_project_trackA.pdf` (specifically Fig. 2, Table IV, Fig. 7, Fig. 8)
- Browser tab open on `https://github.com/tung491/fast-harness`

---

## [0:00 – 0:45] Problem Definition: The Fast-Inference Bottleneck Inversion
**On screen:** Paper PDF (`Fig. 2` & `Table I` / `Table III`).  
**Narration:**
> "Hi, I'm Tung Son Do, presenting **Fast-Harness**, my Track A AI Agent term project. When coding models decode at 30 to 50 tokens per second, LLM generation takes 87.2% of a median agent turn, hiding slow tooling. But when models accelerate to 1,000–1,750 tokens per second on Cerebras, the bottleneck inverts: across 300 baseline Terminal-Bench 2.0 sweeps, generation drops to just 10.8% of the median turn, leaving 89.2% outside generation—mostly in cold `docker exec` forks (194 ms median), verbose ANSI terminal output, synchronous approval stalls, and wide-area HTTP round trips. Even adding optional scripting—our passive Fix arm—fails because the model uses it only 12 times across 30 runs."

---

## [0:45 – 1:45] Agent Design: Roles, Tools, Memory, and Planning
**On screen:** Paper PDF `Fig. 7` (4-layer architecture) and `Table II` (4-pillar design matrix), then quick glance at `experiments/optimizations/combined-tools-ext.ts`.  
**Narration:**
> "To fix this without touching model weights, I designed Fast-Harness around four explicit pillars over unmodified `pi` 1.7.0:
> 1. **Roles:** An orchestrator loop paired with a persistent in-container Python NDJSON-RPC worker (`container_daemon.py`), an async/speculative coordinator (`async_jobs.ts`, `speculate_core.ts`), an output gatekeeper (`opt7-compact-ext.ts`), a keep-alive record/replay proxy (`proxy.mjs`), and a sandbox arbiter.
> 2. **Tools:** Standard `read`, `write`, `edit`, and `bash` routed over persistent RPC, plus `warm_search`, `read_output`, non-blocking job tools (`bash_start`/`status`/`wait`/`kill`), forced `codemode`, and six minimal Tri-Property Sandbox primitives (`snap`, `fork`, `exec`, `diff`, `rollback`, `commit`).
> 3. **Memory:** Four tiers—handle-backed externalized outputs (compacting >2,400 chars while keeping error lines), an mtime/size RAM file cache + 5,000-file index + persistent shell, a 32-entry speculative LRU cache, and CoW snapshots.
> 4. **Planning:** Comparing reactive loops, forced scripting, async steering, speculative dispatch, and Undo-After / $K$-way parallel branch-and-verify."

---

## [1:45 – 3:15] Live Verification Demo ($0 API Cost)
**On screen:** Terminal running live commands in `/Users/tung491/orca/projects/fast_harness`.  
**Commands to run live:**
```bash
# 1. Bucket telemetry closure unit tests (6/6 pass)
python3 -I -m unittest discover -s experiments/tests -v

# 2. Persistent NDJSON-RPC daemon + TypeScript module integration tests (2/2 suites pass)
python3 -I -m unittest discover -s experiments/optimizations -v

# 3. Proxy HTTP keep-alive socket-reuse test (mock provider, $0 API cost)
node experiments/optimizations/test_proxy_keepalive.mjs
```
**Narration:**
> "Because API compute is constrained, every core invariant can be verified locally at zero API cost. First, `test_buckets.py` passes all 6 tests verifying exact four-bucket additive turn closure and rate-limit accounting. Second, `test_optimizations.py` spawns the live Python NDJSON-RPC daemon, tests `ping`, cache misses/hits, in-memory `warm_search`, cache invalidation on write, and persistent shell variables—and loads all 11 TypeScript extensions via `jiti`, testing compaction handles and read-only speculation classification. Third, `test_proxy_keepalive.mjs` spins up our offline mock SSE provider and verifies connection reuse drops to `true` on requests 2 and 3."

*(Optional if Docker is running in background: show `run_mock_smoke.mjs` output or `results/proposals_final/` summary.)*

---

## [3:15 – 4:25] Local Microbenchmark & Empirical Evaluation Results
**On screen:** Terminal running `bench_agent_native_sandbox.py`, then switching to Paper `Table IV`, `Fig. 6`, and `Fig. 8`.  
**Command to run live:**
```bash
python3 experiments/optimizations/bench_agent_native_sandbox.py
```
**Narration:**
> "Running `bench_agent_native_sandbox.py` locally on a 250-file repo demonstrates both local wins: persistent NDJSON-RPC cuts `search` latency 4.3× and shrinks payload bytes by 93.1%, while APFS copy-on-write (`cp -cR`) forks $K=16$ isolated branches in 646.8 ms—faster than one `docker commit` (744.7 ms)—with **0 KiB** of extra data blocks allocated.
> Across 167 live Cerebras runs and two counterfactual simulations, we found a sharp split: **Tier-1 model-transparent upgrades**—warm daemons (P3), handle compaction (P7), Undo-After checkpoints (P5), and colocation (P6)—cut tool duration 3.1×, API spend 38%, approval stalls up to 6.41×, and 1,000 tok/s wall time 1.59× with no accuracy loss. **Tier-2 model-facing changes** (P1, P2, Combined) hit 1.66× speedup and eliminate timeouts, yet degrade accuracy ($p=0.0312$ for P1) or inflate polling spend unless paired with post-training or $K$-way sandbox rollback."

---

## [4:25 – 5:00] Wrap-Up & Repository Tour
**On screen:** GitHub repository `https://github.com/tung491/fast-harness` and `README.md`.  
**Narration:**
> "All source code, tests, benchmark harnesses, `README.md` reproduction steps, and the full Track A paper are publicly available at `github.com/tung491/fast-harness`. Thank you!"
