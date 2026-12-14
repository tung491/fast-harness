// Timing instrumentation for pi 1.7.0, documented extension events only.
// pi itself is not modified. Loaded with: pi -e experiments/instrument/timing-ext.ts
// Env: PI_TIMING_LOG (JSONL output path), PI_RPM_LIMIT (client-side requests/minute cap, 0 = off).
// Timestamps: epoch milliseconds with sub-ms precision (performance.timeOrigin + performance.now()).
import { appendFileSync } from "node:fs";

const LOG = process.env.PI_TIMING_LOG;
const RPM = Number(process.env.PI_RPM_LIMIT ?? "0") || 0;
const SECRET = process.env.CEREBRAS_API_KEY ?? "";
const now = () => performance.timeOrigin + performance.now();

let buf: string[] = [];
let seq = 0;
function rec(t: number, type: string, extra: Record<string, unknown> = {}) {
  buf.push(JSON.stringify({ t, seq: seq++, type, ...extra }));
}
function flush() {
  if (!LOG || buf.length === 0) return;
  let out = buf.join("\n") + "\n";
  if (SECRET.length >= 8 && out.includes(SECRET)) out = out.split(SECRET).join("[REDACTED]");
  appendFileSync(LOG, out);
  buf = [];
}
process.on("exit", flush);

const sent: number[] = []; // request send times for the RPM limiter
const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms));

// per assistant message streaming state
let firstTok: number | null = null;
let lastTok: number | null = null;
let nDeltas = 0;

export default function (pi: any) {
  pi.on("session_start", async () => { rec(now(), "session_start", { rpm_limit: RPM }); });
  pi.on("agent_start", async () => { rec(now(), "agent_start"); });
  pi.on("agent_end", async (e: any) => { rec(now(), "agent_end", { willRetry: e?.willRetry ?? null }); flush(); });
  pi.on("agent_settled", async (e: any) => { rec(now(), "agent_settled", { aborted: e?.aborted ?? null }); flush(); });

  pi.on("turn_start", async (e: any) => { rec(now(), "turn_start", { turnIndex: e?.turnIndex ?? null }); });
  pi.on("turn_end", async (e: any) => {
    const t = now();
    rec(t, "turn_end", { turnIndex: e?.turnIndex ?? null, outcome: e?.outcome ?? null,
      n_tool_results: Array.isArray(e?.toolResults) ? e.toolResults.length : null,
      stopReason: e?.message?.stopReason ?? null });
    flush(); // write cost lands after turn_end, i.e. outside the measured turn
  });

  pi.on("message_start", async (e: any) => {
    const t = now();
    const role = e?.message?.role ?? null;
    if (role === "assistant") { firstTok = null; lastTok = null; nDeltas = 0; }
    rec(t, "message_start", { role });
  });
  pi.on("message_update", async (e: any) => {
    const t = now();
    nDeltas++;
    lastTok = t;
    if (firstTok === null) {
      firstTok = t;
      rec(t, "first_token", { deltaType: e?.assistantMessageEvent?.type ?? null });
    }
  });
  pi.on("message_end", async (e: any) => {
    const t = now();
    const m = e?.message ?? {};
    if (m.role === "assistant" && lastTok !== null) rec(lastTok, "last_token", { n_updates: nDeltas });
    const u = m.usage ?? null;
    rec(t, "message_end", { role: m.role ?? null, stopReason: m.stopReason ?? null,
      usage: u ? { input: u.input ?? null, output: u.output ?? null, cacheRead: u.cacheRead ?? null,
                   cacheWrite: u.cacheWrite ?? null, totalTokens: u.totalTokens ?? null,
                   cost: u.cost?.total ?? null } : null,
      model: m.model ?? null, provider: m.provider ?? null,
      error: m.errorMessage ? String(m.errorMessage).slice(0, 300) : null });
  });

  pi.on("before_provider_request", async (e: any) => {
    const t0 = now();
    if (RPM > 0) {
      while (sent.length && t0 - sent[0] > 60000) sent.shift();
      if (sent.length >= RPM) {
        const wait = sent[0] + 60000 + 250 - now();
        if (wait > 0) { await sleep(wait); rec(t0, "rate_limit_wait_start", { reason: "client_rpm", rpm: RPM });
                        rec(now(), "rate_limit_wait_end", { reason: "client_rpm" }); }
      }
      const tn = now();
      while (sent.length && tn - sent[0] > 60000) sent.shift();
    }
    const t = now();
    sent.push(t);
    const p = e?.payload ?? {};
    let bytes: number | null = null;
    try { bytes = JSON.stringify(p).length; } catch { bytes = null; }
    rec(t, "before_provider_request", { model: p.model ?? null, n_messages: Array.isArray(p.messages) ? p.messages.length : null,
      n_tools: Array.isArray(p.tools) ? p.tools.length : null, payload_bytes: bytes,
      max_tokens: p.max_completion_tokens ?? p.max_tokens ?? null, reasoning_effort: p.reasoning_effort ?? null });
    return undefined; // payload unchanged
  });
  pi.on("after_provider_response", async (e: any) => {
    const t = now();
    const h = e?.headers ?? {};
    const keep: Record<string, string> = {};
    for (const k of Object.keys(h)) if (/ratelimit|retry-after/i.test(k)) keep[k] = String(h[k]);
    rec(t, "after_provider_response", { status: e?.status ?? null, rl_headers: keep });
  });

  pi.on("tool_execution_start", async (e: any) => {
    rec(now(), "tool_execution_start", { toolCallId: e?.toolCallId ?? null, toolName: e?.toolName ?? null,
      parent: e?.parentToolCallId ?? null });
  });
  pi.on("tool_execution_end", async (e: any) => {
    rec(now(), "tool_execution_end", { toolCallId: e?.toolCallId ?? null, toolName: e?.toolName ?? null,
      isError: e?.isError ?? null, durationMs: e?.durationMs ?? null, parent: e?.parentToolCallId ?? null });
  });
  pi.on("session_shutdown", async () => { rec(now(), "session_shutdown"); flush(); });
}
