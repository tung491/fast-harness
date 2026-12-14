// Offline tests for proxy.mjs (mock provider only; no network beyond 127.0.0.1).
// Usage: node /abs/experiments/proxy/test/run_tests.mjs   -> writes test/results/tests.json (checkpointed per test)
import { spawn } from "node:child_process";
import fs from "node:fs";
import path from "node:path";
import crypto from "node:crypto";
import { performance } from "node:perf_hooks";
const HERE = path.dirname(new URL(import.meta.url).pathname);
const PROXY = path.join(HERE, "..", "proxy.mjs");
const MOCK = path.resolve(HERE, "..", "..", "mock_provider.mjs");
const OUT = path.join(HERE, "results"); const WORK = path.join(HERE, "work");
fs.rmSync(WORK, { recursive: true, force: true }); fs.mkdirSync(WORK, { recursive: true }); fs.mkdirSync(OUT, { recursive: true });
const now = () => performance.timeOrigin + performance.now();
const sha = (b) => crypto.createHash("sha256").update(b).digest("hex");
const results = { started_utc: new Date().toISOString(), node: process.version, tests: {} };
const save = () => fs.writeFileSync(path.join(OUT, "tests.json"), JSON.stringify(results, null, 2));
const FAKE_SECRET = "sk-FAKE-TEST-SECRET-0123456789";

function start(script, env) {
  return new Promise((resolve, reject) => {
    const p = spawn(process.execPath, [script], { env: { ...process.env, ...env }, stdio: ["ignore", "pipe", "pipe"] });
    let err = ""; p.stderr.on("data", (d) => (err += d));
    p.stdout.on("data", (d) => { const m = /(?:PROXY|MOCK)_PORT=(\d+)/.exec(String(d)); if (m) resolve({ p, port: Number(m[1]) }); });
    p.on("exit", (c) => reject(new Error(script + " exited " + c + " " + err)));
  });
}
async function post(port, body, headers = {}) { // returns bytes, first-token time, end time
  const t0 = now();
  const r = await fetch("http://127.0.0.1:" + port + "/v1/chat/completions", { method: "POST",
    headers: { "content-type": "application/json", authorization: "Bearer " + FAKE_SECRET, ...headers }, body });
  const reader = r.body.getReader(); const parts = []; let tFirstTok = null, txt = "";
  for (;;) { const { done, value } = await reader.read(); if (done) break; const t = now(); parts.push(Buffer.from(value));
    if (tFirstTok === null) { txt += Buffer.from(value).toString(); if (/"delta":\{"content":"[^"]+"/.test(txt) || /"arguments":"[^"]+"/.test(txt)) tFirstTok = t; } }
  return { status: r.status, buf: Buffer.concat(parts), t0, tFirstTok, tEnd: now() };
}

// ---- T1: pacing accuracy + byte identity on a synthetic 1,000-token response --------------------
const SYN = path.join(WORK, "rec_synthetic");
fs.mkdirSync(SYN, { recursive: true });
{
  const base = { id: "syn", object: "chat.completion.chunk", created: 1, model: "gpt-oss-120b" };
  let s = "data: " + JSON.stringify({ ...base, choices: [{ index: 0, delta: { role: "assistant", content: "" }, finish_reason: null }] }) + "\n\n";
  for (let i = 0; i < 1000; i++) s += "data: " + JSON.stringify({ ...base, choices: [{ index: 0, delta: { content: "t" + (i % 10) + " " }, finish_reason: null }] }) + "\n\n";
  s += "data: " + JSON.stringify({ ...base, choices: [{ index: 0, delta: {}, finish_reason: "stop" }] }) + "\n\n";
  s += "data: " + JSON.stringify({ ...base, choices: [], usage: { prompt_tokens: 10, completion_tokens: 1000, total_tokens: 1010 } }) + "\n\n";
  s += "data: [DONE]\n\n";
  const body = JSON.stringify({ model: "gpt-oss-120b", stream: true, messages: [{ role: "user", content: "synthetic" }] });
  fs.writeFileSync(path.join(SYN, "0001.sse"), s); fs.writeFileSync(path.join(SYN, "0001.req.json"), body);
  fs.writeFileSync(path.join(SYN, "0001.meta.json"), JSON.stringify({ n: 1, status: 200, content_type: "text/event-stream", req_sha256: sha(body), resp_sha256: sha(s), ttft_ms: 200, usage: { completion_tokens: 1000 } }));
  fs.writeFileSync(path.join(SYN, "manifest.json"), JSON.stringify({ n_requests: 1, requests: [{ n: 1 }] }));
  const recorded = fs.readFileSync(path.join(SYN, "0001.sse"));
  const t1 = { speeds: {}, ttft_ms_cfg: 200, reps: 3 };
  for (const tps of [30, 100, 300, 1000]) {
    const run = path.join(WORK, "replay_syn_" + tps);
    const { p, port } = await start(PROXY, { PROXY_MODE: "replay", PROXY_REC_DIR: SYN, PROXY_TPS: String(tps), PROXY_TTFT_MS: "200", PROXY_PORT: "0", PROXY_RUN_DIR: run });
    const reps = [];
    for (let k = 0; k < 3; k++) {
      await fetch("http://127.0.0.1:" + port + "/__proxy/reset", { method: "POST", body: JSON.stringify({ run_dir: run }) });
      const r = await post(port, body);
      const gen = r.tEnd - r.tFirstTok, target = (1000 / tps) * 1000;
      reps.push({ gen_ms: +gen.toFixed(2), target_ms: target, err_pct: +((Math.abs(gen - target) / target) * 100).toFixed(3),
        ttft_ms: +(r.tFirstTok - r.t0).toFixed(2), byte_identical: Buffer.compare(r.buf, recorded) === 0 });
    }
    const div = JSON.parse(fs.readFileSync(path.join(run, "replay_summary.json"), "utf8"));
    p.kill();
    t1.speeds[tps] = { reps, err_pct_max: Math.max(...reps.map((x) => x.err_pct)), all_byte_identical: reps.every((x) => x.byte_identical), n_diverged_last_rep: div.n_diverged };
    results.tests.T1_pacing = t1; save();
  }
  t1.pacing_err_pct_max = Math.max(...Object.values(t1.speeds).map((s) => s.err_pct_max));
  t1.pass = t1.pacing_err_pct_max <= 5 && Object.values(t1.speeds).every((s) => s.all_byte_identical && s.n_diverged_last_rep === 0);
  save();
}

// ---- T2: divergence detection + exhaustion ----------------------------------------------------
{
  const run = path.join(WORK, "replay_divergence");
  const { p, port } = await start(PROXY, { PROXY_MODE: "replay", PROXY_REC_DIR: SYN, PROXY_TPS: "1000", PROXY_TTFT_MS: "0", PROXY_PORT: "0", PROXY_RUN_DIR: run });
  const r1 = await post(port, JSON.stringify({ model: "gpt-oss-120b", stream: true, messages: [{ role: "user", content: "DIFFERENT" }] }));
  const r2 = await post(port, "{}");
  p.kill();
  const summ = JSON.parse(fs.readFileSync(path.join(run, "replay_summary.json"), "utf8"));
  const lines = fs.readFileSync(path.join(run, "proxy.jsonl"), "utf8").trim().split("\n").map((l) => JSON.parse(l));
  results.tests.T2_divergence = { summary: summ, first_log: lines[0], r1_status: r1.status, r2_status: r2.status,
    pass: summ.n_diverged === 2 && summ.first_divergent_index === 1 && summ.n_exhausted === 1 && lines[0].diverged === true && lines[0].divergence?.msg_index === 0 && r2.status === 500 };
  save();
}

// ---- T3: record mode against the mock: byte identity, no pacing, latency logged, no headers -----
{
  const REC = path.join(WORK, "rec_mock");
  const mock = await start(MOCK, { MOCK_PORT: "0", MOCK_TPS: "100", MOCK_TTFT_MS: "80" });
  const { p, port } = await start(PROXY, { PROXY_MODE: "record", PROXY_REC_DIR: REC, PROXY_PORT: "0", PROXY_UPSTREAM: "http://127.0.0.1:" + mock.port });
  const b1 = JSON.stringify({ model: "gpt-oss-120b", stream: true, messages: [{ role: "user", content: "list files" }] });
  const b2 = JSON.stringify({ model: "gpt-oss-120b", stream: true, messages: [{ role: "user", content: "list files" }, { role: "tool", content: "hi" }] });
  const direct = []; const via = [];
  for (let k = 0; k < 3; k++) { direct.push(await post(mock.port, b1)); }
  const v1 = await post(port, b1); const v2 = await post(port, b2); via.push(v1, v2);
  await new Promise((r) => setTimeout(r, 200));
  p.kill(); mock.p.kill();
  const rec1 = fs.readFileSync(path.join(REC, "0001.sse")), rec2 = fs.readFileSync(path.join(REC, "0002.sse"));
  const logs = fs.readFileSync(path.join(REC, "proxy_record.jsonl"), "utf8").trim().split("\n").map((l) => JSON.parse(l));
  let leak = false; for (const f of fs.readdirSync(REC)) { const s = fs.readFileSync(path.join(REC, f), "utf8"); if (s.includes(FAKE_SECRET) || /authorization/i.test(s)) leak = true; }
  const dWall = direct.map((d) => d.tEnd - d.t0).sort((a, b) => a - b)[1];
  const vWall = v1.tEnd - v1.t0;
  results.tests.T3_record = { byte_identical: [Buffer.compare(v1.buf, rec1) === 0, Buffer.compare(v2.buf, rec2) === 0],
    direct_median_wall_ms: +dWall.toFixed(2), via_proxy_wall_ms: +vWall.toFixed(2), wall_delta_ms: +(vWall - dWall).toFixed(2),
    added_latency_logged: logs.map((l) => l.added_latency_ms), recorded_ttft_ms: logs.map((l) => l.ttft_ms), header_or_secret_in_recording: leak,
    pass: Buffer.compare(v1.buf, rec1) === 0 && Buffer.compare(v2.buf, rec2) === 0 && !leak && logs.length === 2 && logs.every((l) => typeof l.added_latency_ms?.ttft_path === "number") && Math.abs(vWall - dWall) < 50 };
  save();
  // T3b: replay the mock recording, bytes identical
  const run = path.join(WORK, "replay_mock");
  const rp = await start(PROXY, { PROXY_MODE: "replay", PROXY_REC_DIR: REC, PROXY_TPS: "100", PROXY_PORT: "0", PROXY_RUN_DIR: run });
  const w1 = await post(rp.port, b1), w2 = await post(rp.port, b2); rp.p.kill();
  const s = JSON.parse(fs.readFileSync(path.join(run, "replay_summary.json"), "utf8"));
  results.tests.T3b_replay_of_recording = { byte_identical: [Buffer.compare(w1.buf, rec1) === 0, Buffer.compare(w2.buf, rec2) === 0], n_diverged: s.n_diverged,
    pass: Buffer.compare(w1.buf, rec1) === 0 && Buffer.compare(w2.buf, rec2) === 0 && s.n_diverged === 0 };
  save();
}
results.finished_utc = new Date().toISOString();
results.tests_pass = Object.values(results.tests).every((t) => t.pass);
save();
console.log(JSON.stringify({ tests_pass: results.tests_pass, pacing_err_pct_max: results.tests.T1_pacing.pacing_err_pct_max }));
process.exit(results.tests_pass ? 0 : 1);
