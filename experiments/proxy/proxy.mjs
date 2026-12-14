// Record/replay proxy for the token-speed sweep (RR-003). OpenAI-compatible chat/completions SSE.
// Binds 127.0.0.1 only. pi reaches it via its provider baseUrl override (http://127.0.0.1:<port>/v1).
// NEVER logs or stores request headers (they carry the API key). Request BODIES are stored (no secrets in them).
//
// Env:
//   PROXY_MODE      record | replay                       (required)
//   PROXY_PORT      listen port (0 = random)              (default 18555; prints "PROXY_PORT=<n>")
//   PROXY_REC_DIR   recording directory (absolute)        (required)
//   PROXY_LOG       per-request JSONL log (absolute)      (default <REC_DIR>/proxy_<mode>.jsonl, or
//                                                           <PROXY_RUN_DIR>/proxy.jsonl if PROXY_RUN_DIR set)
//   PROXY_RUN_DIR   replay: dir for proxy.jsonl + replay_summary.json (checkpointed after each request)
//   record:  PROXY_UPSTREAM  origin to forward to, request path kept (default https://api.cerebras.ai)
//            PROXY_INJECT_JSON  (added 2026-11-30, OpenRouter route) JSON object of top-level body fields that every
//                               chat request must carry (e.g. {"provider":{"only":["cerebras/fp16"],"allow_fallbacks":false}});
//                               a field missing or different in pi's body is set before forwarding (logged injected=[keys]).
//                               NNNN.req.json keeps pi's ORIGINAL body (replay compares pi's bodies); fwd_req_sha256 = forwarded.
//            PROXY_REQUIRE_PROVIDER  (added 2026-11-30) e.g. "Cerebras": the SSE "provider" field of every response is
//                               logged (meta.providers); a 200 response whose providers are not all equal to it (or carry
//                               none) is a violation, appended to <REC_DIR>/PROVIDER_VIOLATIONS.jsonl.
//            PROXY_KEEPALIVE_OPT     "1" to enable persistent upstream HTTP/HTTPS keep-alive agent + startup pre-warm + TCP_NODELAY (Proposal #6)
//   replay:  PROXY_TPS       output tokens/s (e.g. 30, 100, 300, 1000)   (required)
//            PROXY_TTFT_MS   "recorded" (recorded TTFT of request n, default) or a number of ms
//            PROXY_TOKEN_WEIGHT  chars (default: usage.completion_tokens spread over token-bearing
//                                events by text length) | events (1 token per token-bearing event)
// Control: GET /__proxy/status ; POST /__proxy/reset {"run_dir":"/abs"} (replay: restart request counter).
import http from "node:http";
import https from "node:https";
import fs from "node:fs";
import path from "node:path";
import crypto from "node:crypto";
import { performance } from "node:perf_hooks";

const MODE = process.env.PROXY_MODE;
const REC = process.env.PROXY_REC_DIR;
if (!["record", "replay"].includes(MODE) || !REC || !path.isAbsolute(REC)) {
  console.error("need PROXY_MODE=record|replay and absolute PROXY_REC_DIR"); process.exit(2);
}
const now = () => performance.timeOrigin + performance.now(); // epoch ms, sub-ms
const sha = (b) => crypto.createHash("sha256").update(b).digest("hex");
const pad = (n) => String(n).padStart(4, "0");
const sleepUntil = (t) => new Promise((r) => { const d = t - now(); d > 0 ? setTimeout(r, d) : setImmediate(r); });
fs.mkdirSync(REC, { recursive: true });
let runDir = process.env.PROXY_RUN_DIR || null;
let logPath = process.env.PROXY_LOG || (runDir ? path.join(runDir, "proxy.jsonl") : path.join(REC, "proxy_" + MODE + ".jsonl"));
if (runDir) fs.mkdirSync(runDir, { recursive: true });
const log = (o) => fs.appendFileSync(logPath, JSON.stringify(o) + "\n");

// ---- SSE helpers -----------------------------------------------------------
export function splitEvents(buf) { // exact byte-preserving split on blank-line boundaries
  const s = buf.toString("utf8"); const out = []; let i = 0;
  while (i < s.length) { const j = s.indexOf("\n\n", i); if (j < 0) { out.push(s.slice(i)); break; } out.push(s.slice(i, j + 2)); i = j + 2; }
  return out;
}
export function eventText(ev) { // streamed output text carried by one SSE event ("" if none)
  let t = "";
  for (const line of ev.split("\n")) {
    if (!line.startsWith("data:")) continue;
    const d = line.slice(5).trim(); if (!d || d === "[DONE]") continue;
    let o; try { o = JSON.parse(d); } catch { continue; }
    for (const c of o.choices ?? []) {
      const dl = c.delta ?? {};
      for (const k of ["content", "reasoning", "reasoning_content", "refusal"]) if (typeof dl[k] === "string") t += dl[k];
      for (const tc of dl.tool_calls ?? []) { t += tc.function?.name ?? ""; t += tc.function?.arguments ?? ""; }
    }
  }
  return t;
}
export function usageOf(events) {
  for (let i = events.length - 1; i >= 0; i--) for (const line of events[i].split("\n")) {
    if (!line.startsWith("data:")) continue; const d = line.slice(5).trim();
    try { const o = JSON.parse(d); if (o.usage) return o.usage; } catch {}
  }
  return null;
}
// schedule: event i (token-bearing, carrying w_i tokens) is sent at TTFT + C_{i-1}/R (C = cumulative tokens),
// non-token events go out with the next scheduled point; the stream ends at TTFT + N/R.
export function schedule(events, tps, ttftMs, weightMode = "chars") {
  const texts = events.map(eventText);
  const tokIdx = texts.map((t, i) => (t.length ? i : -1)).filter((i) => i >= 0);
  const u = usageOf(events);
  const N = weightMode === "events" ? tokIdx.length : (u?.completion_tokens ?? tokIdx.length);
  const totalChars = tokIdx.reduce((a, i) => a + texts[i].length, 0) || 1;
  const offs = new Array(events.length); let cum = 0; let seenTok = false;
  for (let i = 0; i < events.length; i++) {
    if (texts[i].length) {
      seenTok = true; offs[i] = ttftMs + (cum / tps) * 1000;
      cum += weightMode === "events" ? 1 : (N * texts[i].length) / totalChars;
    } else offs[i] = seenTok ? ttftMs + (cum / tps) * 1000 : (i === 0 ? 0 : ttftMs); // role/header chunk before first token -> at TTFT
  }
  // trailing non-token events (finish_reason, usage, [DONE]) at end of generation
  for (let i = events.length - 1; i >= 0 && !texts[i].length; i--) offs[i] = ttftMs + (cum / tps) * 1000;
  if (!tokIdx.length) offs.fill(ttftMs);
  return { offs, N, nTokenEvents: tokIdx.length, genMs: (cum / tps) * 1000 };
}

// ---- record mode -----------------------------------------------------------
const UP = new URL(process.env.PROXY_UPSTREAM || "https://api.cerebras.ai");
const INJECT = process.env.PROXY_INJECT_JSON ? JSON.parse(process.env.PROXY_INJECT_JSON) : null;
const REQPROV = process.env.PROXY_REQUIRE_PROVIDER || null;
const KEEPALIVE_OPT = process.env.PROXY_KEEPALIVE_OPT === "1";
const kaAgent = KEEPALIVE_OPT
  ? new (UP.protocol === "https:" ? https : http).Agent({ keepAlive: true, keepAliveMsecs: 30000, maxSockets: 8, maxFreeSockets: 4, scheduling: "lifo" })
  : undefined;
function prewarmUpstream() {
  if (!KEEPALIVE_OPT || MODE !== "record") return;
  const lib = UP.protocol === "https:" ? https : http;
  const t0 = now();
  const pwPath = process.env.PROXY_PREWARM_PATH || (UP.hostname.includes("openrouter") ? "/api/v1/models" : "/v1/models");
  const req = lib.request({
    protocol: UP.protocol, hostname: UP.hostname, port: UP.port || (UP.protocol === "https:" ? 443 : 80),
    method: "HEAD", path: pwPath, agent: kaAgent,
  }, (res) => {
    res.resume();
    res.on("end", () => log({ mode: "prewarm", path: pwPath, status: res.statusCode, ms: +(now() - t0).toFixed(3) }));
  });
  req.on("error", (e) => log({ mode: "prewarm", path: pwPath, error: String(e.code || e.message), ms: +(now() - t0).toFixed(3) }));
  req.setTimeout(3000, () => req.destroy());
  req.end();
}
function providersOf(events) { const s = new Set();
  for (const ev of events) for (const line of ev.split("\n")) { if (!line.startsWith("data:")) continue;
    try { const o = JSON.parse(line.slice(5).trim()); if (typeof o.provider === "string") s.add(o.provider); } catch {} }
  return [...s]; }
function injectBody(body) { // -> { fwd: Buffer, injected: [keys] }
  if (!INJECT) return { fwd: body, injected: [] };
  let o; try { o = JSON.parse(body.toString("utf8")); } catch { return { fwd: body, injected: ["UNPARSEABLE_NOT_INJECTED"] }; }
  const inj = []; for (const [k, v] of Object.entries(INJECT)) if (JSON.stringify(o[k]) !== JSON.stringify(v)) { o[k] = v; inj.push(k); }
  return inj.length ? { fwd: Buffer.from(JSON.stringify(o)), injected: inj } : { fwd: body, injected: [] }; }
let recN = 0;
function manifestUpdate(entry) {
  const mp = path.join(REC, "manifest.json");
  let m = { mode: "record", upstream_origin: UP.origin, created_utc: new Date().toISOString(), requests: [] };
  try { m = JSON.parse(fs.readFileSync(mp, "utf8")); } catch {}
  m.requests.push(entry); m.n_requests = m.requests.length;
  fs.writeFileSync(mp + ".tmp", JSON.stringify(m, null, 2)); fs.renameSync(mp + ".tmp", mp);
}
function handleRecord(req, res, body, tReqEnd) {
  const isChat = req.method === "POST" && req.url.includes("chat/completions");
  const n = isChat ? ++recN : 0;
  const headers = { ...req.headers }; delete headers.host; delete headers["accept-encoding"];
  if (!KEEPALIVE_OPT) delete headers.connection;
  else req.socket?.setNoDelay(true);
  const { fwd, injected } = isChat ? injectBody(body) : { fwd: body, injected: [] };
  headers["content-length"] = String(fwd.length);
  const lib = UP.protocol === "https:" ? https : http;
  const chunks = []; const chunkT = []; let tFirstByte = null, tFirstWrite = null, tFirstTok = null, writeMs = 0, status = 0;
  let connReused = null, socketMs = null, lookupMs = null, connectMs = null, tlsMs = null;
  const reqOpts = { protocol: UP.protocol, hostname: UP.hostname, port: UP.port || (UP.protocol === "https:" ? 443 : 80),
    method: req.method, path: req.url, headers, ...(kaAgent ? { agent: kaAgent } : {}) };
  const up = lib.request(reqOpts, (ur) => {
    status = ur.statusCode;
    const rh = { ...ur.headers }; delete rh["content-length"]; delete rh["transfer-encoding"]; delete rh.connection;
    res.writeHead(ur.statusCode, rh); res.socket?.setNoDelay(true);
    let tail = "";
    ur.on("data", (c) => {
      const t = now(); if (tFirstByte === null) tFirstByte = t;
      const w0 = now(); res.write(c); const w1 = now(); writeMs += w1 - w0; if (tFirstWrite === null) tFirstWrite = w1;
      if (!isChat) return;
      chunks.push(c); chunkT.push(+(t - tReqEnd).toFixed(3));
      if (tFirstTok === null) { tail += c.toString("utf8"); const evs = tail.split("\n\n"); tail = evs.pop();
        if (evs.some((e) => eventText(e + "\n\n").length)) tFirstTok = t; }
    });
    ur.on("end", () => {
      const tUpEnd = now(); res.end(); const tCliEnd = now();
      if (!isChat) { log({ mode: "record", passthrough: req.url, status }); return; }
      const sse = Buffer.concat(chunks); const evs = splitEvents(sse); const u = usageOf(evs);
      const providers = providersOf(evs);
      const provOk = REQPROV ? (status !== 200 ? null : (providers.length > 0 && providers.every((p) => p === REQPROV))) : null;
      if (provOk === false) fs.appendFileSync(path.join(REC, "PROVIDER_VIOLATIONS.jsonl"), JSON.stringify({ n, status, providers, required: REQPROV, ts_utc: new Date().toISOString() }) + "\n");
      const meta = { n, status, path: req.url, content_type: ur.headers["content-type"] ?? null,
        providers, provider_required: REQPROV, provider_ok: provOk, injected, fwd_req_sha256: sha(fwd),
        generation_id: ur.headers["x-generation-id"] ?? null,
        ratelimit_headers: Object.fromEntries(Object.entries(ur.headers).filter(([k]) => k.startsWith("x-ratelimit"))),
        req_sha256: sha(body), resp_sha256: sha(sse), resp_bytes: sse.length, n_events: evs.length,
        n_token_events: evs.filter((e) => eventText(e).length).length, usage: u,
        ttft_ms: tFirstTok ? +(tFirstTok - tReqEnd).toFixed(3) : null,
        first_byte_ms: tFirstByte ? +(tFirstByte - tReqEnd).toFixed(3) : null,
        stream_ms: +(tUpEnd - tReqEnd).toFixed(3), chunk_t_ms: chunkT,
        ...(KEEPALIVE_OPT ? { conn_reused: connReused, socket_ms: socketMs, lookup_ms: lookupMs, connect_ms: connectMs, tls_ms: tlsMs } : {}) };
      fs.writeFileSync(path.join(REC, pad(n) + ".sse"), sse);
      fs.writeFileSync(path.join(REC, pad(n) + ".meta.json"), JSON.stringify(meta, null, 2));
      manifestUpdate({ n, status, req_sha256: meta.req_sha256, resp_sha256: meta.resp_sha256, ttft_ms: meta.ttft_ms,
        completion_tokens: u?.completion_tokens ?? null });
      log({ mode: "record", n, status, ts_utc: new Date(tReqEnd).toISOString(), req_bytes: body.length, req_sha256: meta.req_sha256,
        providers, provider_ok: provOk, injected, cost_usd: u?.cost ?? null,
        resp_bytes: sse.length, ttft_ms: meta.ttft_ms, stream_ms: meta.stream_ms, completion_tokens: u?.completion_tokens ?? null,
        ...(KEEPALIVE_OPT ? { conn_reused: connReused, socket_ms: socketMs, lookup_ms: lookupMs, connect_ms: connectMs, tls_ms: tlsMs } : {}),
        added_latency_ms: { dispatch: +(tDispatch - tReqEnd).toFixed(3), first_byte_forward: tFirstWrite ? +(tFirstWrite - tFirstByte).toFixed(3) : null,
          total_write_ms: +writeMs.toFixed(3), end_forward: +(tCliEnd - tUpEnd).toFixed(3),
          ttft_path: +((tDispatch - tReqEnd) + (tFirstWrite ? tFirstWrite - tFirstByte : 0)).toFixed(3) } });
    });
  });
  if (KEEPALIVE_OPT) {
    up.on("socket", (sock) => {
      const ts = now();
      connReused = Boolean(up.reusedSocket);
      socketMs = +(ts - tReqEnd).toFixed(3);
      sock.setNoDelay?.(true);
      if (!connReused) {
        sock.once("lookup", () => { lookupMs = +(now() - ts).toFixed(3); });
        sock.once("connect", () => { connectMs = +(now() - ts).toFixed(3); });
        sock.once("secureConnect", () => { tlsMs = +(now() - ts).toFixed(3); });
      }
    });
  }
  up.on("error", (e) => { log({ mode: "record", n, upstream_error: String(e.code || e.message) }); if (!res.headersSent) res.writeHead(502); res.end(); });
  if (isChat) fs.writeFileSync(path.join(REC, pad(n) + ".req.json"), body); // body only, never headers
  up.end(fwd); const tDispatch = now();
}

// ---- replay mode -----------------------------------------------------------
const TPS = Number(process.env.PROXY_TPS);
const TTFT_CFG = process.env.PROXY_TTFT_MS ?? "recorded";
const WMODE = process.env.PROXY_TOKEN_WEIGHT ?? "chars";
if (MODE === "replay" && !(TPS > 0)) { console.error("replay needs PROXY_TPS > 0"); process.exit(2); }
let rep = { n: 0, diverged: 0, first_divergent: null, exhausted: 0 };
function firstMsgDiff(a, b) {
  try { const A = JSON.parse(a), B = JSON.parse(b); const ma = A.messages ?? [], mb = B.messages ?? [];
    for (let i = 0; i < Math.max(ma.length, mb.length); i++) if (JSON.stringify(ma[i]) !== JSON.stringify(mb[i])) return { msg_index: i, n_msgs_replay: ma.length, n_msgs_rec: mb.length };
    const ka = { ...A, messages: 0 }, kb = { ...B, messages: 0 };
    return JSON.stringify(ka) === JSON.stringify(kb) ? { msg_index: null, note: "same JSON, different bytes" } : { msg_index: null, note: "non-message fields differ" };
  } catch { return { msg_index: null, note: "unparseable" }; }
}
function writeSummary() {
  if (!runDir) return; const p = path.join(runDir, "replay_summary.json");
  fs.writeFileSync(p + ".tmp", JSON.stringify({ rec_dir: REC, tps: TPS, ttft: TTFT_CFG, token_weight: WMODE, n_requests: rep.n,
    n_diverged: rep.diverged, diverged: rep.diverged > 0, first_divergent_index: rep.first_divergent, n_exhausted: rep.exhausted,
    n_recorded: recCount(), updated_utc: new Date().toISOString() }, null, 2)); fs.renameSync(p + ".tmp", p);
}
const recCount = () => { try { return JSON.parse(fs.readFileSync(path.join(REC, "manifest.json"), "utf8")).n_requests; } catch { return null; } };
async function handleReplay(req, res, body, tReqEnd) {
  if (!(req.method === "POST" && req.url.includes("chat/completions"))) { res.writeHead(404); res.end("{}"); return; }
  const n = ++rep.n; const base = path.join(REC, pad(n));
  if (!fs.existsSync(base + ".sse")) {
    rep.exhausted++; rep.diverged++; rep.first_divergent ??= n; writeSummary();
    log({ mode: "replay", n, exhausted: true, diverged: true, req_sha256: sha(body) });
    res.writeHead(500, { "content-type": "application/json" }); res.end(JSON.stringify({ error: { message: "replay exhausted: no recorded response " + n } })); return;
  }
  const sse = fs.readFileSync(base + ".sse"); const meta = JSON.parse(fs.readFileSync(base + ".meta.json", "utf8"));
  const recBody = fs.readFileSync(base + ".req.json"); const reqSha = sha(body); const div = reqSha !== meta.req_sha256;
  if (div) { rep.diverged++; rep.first_divergent ??= n; }
  const ttft = TTFT_CFG === "recorded" ? (meta.ttft_ms ?? 0) : Number(TTFT_CFG);
  const evs = splitEvents(sse); const sch = schedule(evs, TPS, ttft, WMODE);
  res.writeHead(meta.status || 200, { "content-type": meta.content_type || "text/event-stream", ...(meta.ratelimit_headers || {}) });
  res.socket?.setNoDelay(true); res.flushHeaders?.();
  const t0 = tReqEnd; let tFirstTok = null, maxLate = 0;
  for (let i = 0; i < evs.length; i++) {
    const target = t0 + sch.offs[i]; await sleepUntil(target);
    // send every event already due in one write (keeps 1000 tok/s accurate despite ~1 ms timer granularity)
    let j = i, s = evs[i]; while (j + 1 < evs.length && t0 + sch.offs[j + 1] <= now()) s += evs[++j];
    const t = now(); maxLate = Math.max(maxLate, t - target); res.write(s);
    if (tFirstTok === null && sch.offs[i] >= ttft && evs.slice(i, j + 1).some((e) => eventText(e).length)) tFirstTok = t;
    i = j;
  }
  res.end(); const tEnd = now();
  const served_ms = tFirstTok ? tEnd - tFirstTok : null;
  log({ mode: "replay", n, ts_utc: new Date(tReqEnd).toISOString(), tps: TPS, req_sha256: reqSha, rec_req_sha256: meta.req_sha256, diverged: div,
    ...(div ? { divergence: firstMsgDiff(body.toString(), recBody.toString()) } : {}),
    recorded_tokens: sch.N, n_token_events: sch.nTokenEvents, ttft_target_ms: ttft, ttft_served_ms: tFirstTok ? +(tFirstTok - t0).toFixed(3) : null,
    gen_target_ms: +sch.genMs.toFixed(3), gen_served_ms: served_ms === null ? null : +served_ms.toFixed(3),
    served_tps: served_ms ? +(sch.N / (served_ms / 1000)).toFixed(2) : null, max_late_ms: +maxLate.toFixed(3), resp_sha256: meta.resp_sha256 });
  writeSummary();
}

// ---- server ----------------------------------------------------------------
const srv = http.createServer(async (req, res) => {
  const parts = []; for await (const c of req) parts.push(c); const body = Buffer.concat(parts); const tReqEnd = now();
  if (req.url.startsWith("/__proxy/")) {
    if (req.url.startsWith("/__proxy/reset") && req.method === "POST") {
      let o = {}; try { o = JSON.parse(body.toString() || "{}"); } catch {}
      rep = { n: 0, diverged: 0, first_divergent: null, exhausted: 0 };
      if (o.run_dir && path.isAbsolute(o.run_dir)) { runDir = o.run_dir; fs.mkdirSync(runDir, { recursive: true }); logPath = path.join(runDir, "proxy.jsonl"); writeSummary(); }
    }
    res.writeHead(200, { "content-type": "application/json" });
    res.end(JSON.stringify({ mode: MODE, rec_dir: REC, tps: TPS || null, ttft: TTFT_CFG, log: logPath, run_dir: runDir, replay: rep, recorded: recN })); return;
  }
  try { MODE === "record" ? handleRecord(req, res, body, tReqEnd) : await handleReplay(req, res, body, tReqEnd); }
  catch (e) { log({ mode: MODE, error: String(e?.message || e) }); if (!res.headersSent) res.writeHead(500); res.end(); }
});
if (process.argv[1] && import.meta.url === "file://" + process.argv[1]) {
  srv.listen(Number(process.env.PROXY_PORT ?? 18555), "127.0.0.1", () => {
    console.log("PROXY_PORT=" + srv.address().port + " MODE=" + MODE);
    if (MODE === "replay") writeSummary();
    prewarmUpstream();
  });
}
