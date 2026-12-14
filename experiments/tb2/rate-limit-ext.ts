// Client-side pacing for the Cerebras free-trial token-per-minute (TPM) limit and request-per-hour cap.
// Harness fix after pilot live_001/live_002: a 429 "token_quota_exceeded" is treated by pi 1.7.0 as a
// non-retryable quota error and ends the agent. Probed provider accounting (2026-11-30, see
// results/pilot/tpm_probe.md): at request start Cerebras charges prompt tokens (cached included) +
// min(max_tokens, 16384) against a 30000-token bucket refilling at 500 tok/s, and refunds the unused output
// reservation at completion. This extension tracks that bucket from the x-ratelimit-remaining-tokens-minute
// header and delays a request in before_provider_request until the predicted bucket covers its cost. It never
// modifies the payload. Each wait is written to PI_TIMING_LOG as rate_limit_wait_start/end (reason
// client_tpm|client_rph) so buckets.py counts it as rate-limit wait, separate from the four buckets (RR-009).
// Load BEFORE timing-ext.ts.
// v3 (2026-11-30, record-path task): (a) a wait's rate_limit_wait_start is written BEFORE sleeping so a run-time
// watchdog (active_timeout.py, FH_TIMEOUT_POLICY=active) sees an in-progress wait; (b) the provider TPM 429
// (token_quota_exceeded) that pi 1.7.0 does not retry is made survivable: after_provider_response records the 429
// and its x-ratelimit-reset-tokens-minute / remaining headers; agent_before_settle (pi's documented last actionable
// boundary) omits the failed assistant error from context (context_edit, as pi's own retry does) and requests one
// continuation; the next before_provider_request then WAITS until the TPM window has reset (logged as
// rate_limit_wait_start/end reason provider_tpm_429, separate from the four buckets), so the re-sent request body
// is the same conversation the 429 rejected. Bounded by PI_TPM_429_MAX_CONT (default 8) continuations per error
// streak. Env: PI_TPM_429_WAIT_MS (fallback wait when no reset header and limiter off, default 60000).
// Env: PI_TIMING_LOG, PI_TPM_LIMIT (bucket size, default 30000; 0 = off), PI_RPH_LIMIT (default 145; 0 = off),
//      PI_TPM_BYTES_PER_TOK (default 3.8, conservative vs observed 4.17), PI_TPM_MAX_WAIT_MS (default 62000)
import { appendFileSync } from "node:fs";
const LOG = process.env.PI_TIMING_LOG;
const CAP = Number(process.env.PI_TPM_LIMIT ?? "30000") || 0;
const RPH = Number(process.env.PI_RPH_LIMIT ?? "145") || 0;
const BPT = Number(process.env.PI_TPM_BYTES_PER_TOK ?? "3.8");
const MAXW = Number(process.env.PI_TPM_MAX_WAIT_MS ?? "62000");
const REFILL = CAP / 60000; // tokens per ms
const MAXC = Number(process.env.PI_TPM_429_MAX_CONT ?? "8");
const W429 = Number(process.env.PI_TPM_429_WAIT_MS ?? "60000");
const TPM429 = /token_quota_exceeded|too_many_tokens|tokens per minute/i;
let p429: { t: number; until: number } | null = null; // last provider TPM 429 not yet followed by a sent request
let lastErr: { ts: number; msg: string } | null = null; // last assistant TPM-429 error message (pi gave up on it?)
let conts = 0, n429 = 0;
const now = () => performance.timeOrigin + performance.now();
const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms));
let seq = 1_000_000_000;
const rec = (t: number, type: string, extra: Record<string, unknown> = {}) => {
  if (LOG) appendFileSync(LOG, JSON.stringify({ t, seq: seq++, type, src: "rate-limit-ext", ...extra }) + "\n");
};
const sent: number[] = [];
// bucket state: value at time bt (after accounting for known refunds)
let bucket = CAP, bt = 0, lastReserve = 0;
const predicted = (t: number) => Math.min(CAP, bucket + (t - bt) * REFILL);
export default function (pi: any) {
  pi.on("before_provider_request", async (e: any) => {
    const p = e?.payload ?? {};
    let bytes = 0; try { bytes = JSON.stringify(p).length; } catch {}
    const maxTok = Number(p.max_completion_tokens ?? p.max_tokens ?? 16384);
    const reserve = Math.min(maxTok, 16384);
    const cost = Math.ceil(bytes / BPT) + reserve;
    const t0 = now(); let reason: string | null = null; let started = false;
    for (;;) {
      const t = now();
      let wait = 0, why: string | null = null;
      if (CAP > 0 && bt > 0 && predicted(t) < cost * 1.03) {
        wait = Math.min((cost * 1.03 - predicted(t)) / REFILL + 50, MAXW - (t - t0)); why = "client_tpm";
      }
      if (p429) { wait = Math.max(wait, p429.until - t); if (wait > 0) why = "provider_tpm_429"; } // after a 429: max(reset window, bucket refill)
      const inHour = sent.filter((s) => t - s < 3_600_000);
      if (RPH > 0 && inHour.length >= RPH) { wait = Math.max(wait, inHour[0] + 3_600_000 - t + 50); why = "client_rph"; }
      if (wait <= 0) break;
      if (!started) { reason = why; started = true;
        rec(t0, "rate_limit_wait_start", { reason, est_cost_tokens: cost, predicted_bucket: Math.round(predicted(t0)), planned_wait_ms: Math.round(wait) }); }
      await sleep(Math.min(wait, 5000));
    }
    if (started) rec(now(), "rate_limit_wait_end", { reason, predicted_bucket: Math.round(predicted(now())), cost_exceeds_cap: cost > CAP, waited_ms: Math.round(now() - t0) });
    p429 = null;
    const ts = now(); sent.push(ts);
    if (CAP > 0) { bucket = predicted(ts) - cost; bt = ts; lastReserve = reserve; }
    return undefined;
  });
  pi.on("after_provider_response", async (e: any) => {
    const h = e?.headers ?? {};
    let rem: number | null = null;
    for (const k of Object.keys(h)) if (k.toLowerCase() === "x-ratelimit-remaining-tokens-minute") rem = Number(h[k]);
    if (CAP > 0 && rem !== null && Number.isFinite(rem)) { bucket = rem; bt = now(); }
    if (e?.status === 429) {
      const g = (name: string) => { for (const k of Object.keys(h)) if (k.toLowerCase() === name) return Number(h[k]); return NaN; };
      const reset = g("x-ratelimit-reset-tokens-minute"), ra = g("retry-after"), t = now();
      const ms = Number.isFinite(reset) ? reset * 1000 + 250 : Number.isFinite(ra) ? ra * 1000 + 250 : (CAP > 0 ? Math.max(0, (CAP * 0.9) / REFILL) : W429);
      p429 = { t, until: t + Math.min(ms, MAXW) }; n429++;
      rec(t, "provider_429", { n: n429, reset_s: Number.isFinite(reset) ? reset : null, retry_after_s: Number.isFinite(ra) ? ra : null, remaining_tokens: rem, wait_until_ms: Math.round(ms) });
    }
  });
  pi.on("agent_before_settle", async (e: any) => {
    if (!lastErr || conts >= MAXC) return undefined;
    conts++;
    const ctx = e?.context ?? {};
    const llm: any[] = ctx.llmMessages ?? [];
    const lastM = llm[llm.length - 1];
    const entries = [...(e?.entries ?? [])];
    let omitted = false;
    if (lastM?.role === "assistant" && lastM?.stopReason === "error") {
      // pi did not already omit the failed attempt: omit it ourselves so the context can continue
      for (const en of ctx.contextEntries ?? []) if (en?.type === "message" && en.message?.timestamp === lastErr.ts && en.message?.stopReason === "error") {
        entries.push({ type: "context_edit", targetId: en.id, replacement: null }); omitted = true; }
    }
    rec(now(), "tpm_429_continue", { attempt: conts, max: MAXC, omitted_by_ext: omitted, error_ts: lastErr.ts });
    lastErr = null;
    return { entries, continue: true };
  });
  pi.on("message_end", async (e: any) => {
    const m = e?.message ?? {};
    if (m.role === "assistant") {
      if (m.stopReason === "error" && TPM429.test(String(m.errorMessage ?? ""))) lastErr = { ts: m.timestamp, msg: String(m.errorMessage).slice(0, 200) };
      else if (m.stopReason !== "error" && m.stopReason !== "aborted") { lastErr = null; conts = 0; }
    }
    if (m.role !== "assistant" || CAP <= 0) return;
    const out = m.usage?.output ?? 0;
    if (lastReserve > 0) { bucket = predicted(now()) + Math.max(0, lastReserve - out); bt = now(); lastReserve = 0; }
  });
}
