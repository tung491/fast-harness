// Test PROXY_KEEPALIVE_OPT=1 against mock_provider.mjs (verifies conn_reused=true on request >=2)
import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import fs from "node:fs";
import path from "node:path";

const HERE = path.dirname(new URL(import.meta.url).pathname);
const PROXY = path.resolve(HERE, "..", "proxy", "proxy.mjs");
const MOCK = path.resolve(HERE, "..", "mock_provider.mjs");
const TMP = path.join(HERE, "_tmp_ka_test");
fs.rmSync(TMP, { recursive: true, force: true });
fs.mkdirSync(TMP, { recursive: true });

function start(script, env) {
  return new Promise((resolve, reject) => {
    const p = spawn(process.execPath, [script], { env: { ...process.env, ...env }, stdio: ["ignore", "pipe", "pipe"] });
    let err = "";
    p.stderr.on("data", (d) => (err += d));
    p.stdout.on("data", (d) => {
      const m = /(?:PROXY|MOCK)_PORT=(\d+)/.exec(String(d));
      if (m) resolve({ p, port: Number(m[1]) });
    });
    p.on("exit", (c) => reject(new Error(script + " exited " + c + " " + err)));
  });
}

const mock = await start(MOCK, { MOCK_PORT: "0", MOCK_TPS: "200", MOCK_TTFT_MS: "20" });
const rec = path.join(TMP, "rec");
const proxy = await start(PROXY, {
  PROXY_MODE: "record",
  PROXY_PORT: "0",
  PROXY_REC_DIR: rec,
  PROXY_UPSTREAM: "http://127.0.0.1:" + mock.port,
  PROXY_KEEPALIVE_OPT: "1",
});

try {
  const body = JSON.stringify({ model: "gpt-oss-120b", stream: true, messages: [{ role: "user", content: "hi" }] });
  for (let i = 0; i < 3; i++) {
    const r = await fetch("http://127.0.0.1:" + proxy.port + "/v1/chat/completions", {
      method: "POST",
      headers: { "content-type": "application/json", authorization: "Bearer test" },
      body,
    });
    await r.text();
  }
  await new Promise((r) => setTimeout(r, 100));
  const m1 = JSON.parse(fs.readFileSync(path.join(rec, "0001.meta.json"), "utf8"));
  const m2 = JSON.parse(fs.readFileSync(path.join(rec, "0002.meta.json"), "utf8"));
  const m3 = JSON.parse(fs.readFileSync(path.join(rec, "0003.meta.json"), "utf8"));
  assert.equal(m2.conn_reused, true, "expected request 2 to reuse keep-alive socket");
  assert.equal(m3.conn_reused, true, "expected request 3 to reuse keep-alive socket");
  console.log("PROXY_KEEPALIVE_OK", { r1_reused: m1.conn_reused, r2_reused: m2.conn_reused, r3_reused: m3.conn_reused });
} finally {
  proxy.p.kill();
  mock.p.kill();
  fs.rmSync(TMP, { recursive: true, force: true });
}
