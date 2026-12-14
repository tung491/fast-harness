// Offline OpenAI-compatible mock (no network) that injects Cerebras-style TPM 429s, for testing
// rate-limit-ext.ts 429 survival. Request n (1-based) listed in MOCK_429_AT gets HTTP 429 with the body
// Cerebras returned in pilot live_001 (token_quota_exceeded). Other requests: turn 1 -> one bash tool call,
// after a tool result -> final text (same script as experiments/mock_provider.mjs).
// Env: MOCK_PORT (0 = random; prints MOCK_PORT=<n>), MOCK_429_AT (e.g. "2" or "2,3"), MOCK_429_RESET_S (default 3)
import http from "node:http";
const AT = new Set(String(process.env.MOCK_429_AT ?? "2").split(",").filter(Boolean).map(Number));
const RESET = String(process.env.MOCK_429_RESET_S ?? "3");
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
let n = 0;
const srv = http.createServer(async (req, res) => {
  let body = ""; for await (const c of req) body += c;
  if (!req.url.includes("chat/completions")) { res.writeHead(404); res.end("{}"); return; }
  const k = ++n; console.log(JSON.stringify({ n: k, t: Date.now(), status: AT.has(k) ? 429 : 200 }));
  if (AT.has(k)) {
    res.writeHead(429, { "content-type": "application/json", "x-ratelimit-limit-tokens-minute": "30000",
      "x-ratelimit-remaining-tokens-minute": "0", "x-ratelimit-reset-tokens-minute": RESET });
    res.end(JSON.stringify({ message: "Tokens per minute limit exceeded - too many tokens processed.", type: "too_many_tokens_error", param: "quota", code: "token_quota_exceeded" }));
    return;
  }
  let p = {}; try { p = JSON.parse(body); } catch {}
  const msgs = p.messages ?? []; const last = msgs[msgs.length - 1] ?? {}; const toolTurn = last.role !== "tool";
  res.writeHead(200, { "content-type": "text/event-stream", "x-ratelimit-remaining-tokens-minute": "29000", "x-ratelimit-limit-tokens-minute": "30000" });
  const base = { id: "mock-" + k, object: "chat.completion.chunk", created: 1796000000, model: p.model ?? "gpt-oss-120b" };
  const send = (o) => res.write("data: " + JSON.stringify({ ...base, ...o }) + "\n\n");
  await sleep(50); let m = 0;
  send({ choices: [{ index: 0, delta: { role: "assistant", content: "" }, finish_reason: null }] });
  if (toolTurn) {
    for (const w of ["I will ", "list files."]) { send({ choices: [{ index: 0, delta: { content: w }, finish_reason: null }] }); m++; }
    send({ choices: [{ index: 0, delta: { tool_calls: [{ index: 0, id: "call_mock1", type: "function", function: { name: "bash", arguments: '{"command":"echo hi"}' } }] }, finish_reason: null }] }); m++;
    send({ choices: [{ index: 0, delta: {}, finish_reason: "tool_calls" }] });
  } else {
    for (const w of ["Done ", "."]) { send({ choices: [{ index: 0, delta: { content: w }, finish_reason: null }] }); m++; }
    send({ choices: [{ index: 0, delta: {}, finish_reason: "stop" }] });
  }
  send({ choices: [], usage: { prompt_tokens: Math.round(body.length / 4), completion_tokens: m, total_tokens: Math.round(body.length / 4) + m } });
  res.write("data: [DONE]\n\n"); res.end();
});
srv.listen(Number(process.env.MOCK_PORT ?? 0), "127.0.0.1", () => console.log("MOCK_PORT=" + srv.address().port));
