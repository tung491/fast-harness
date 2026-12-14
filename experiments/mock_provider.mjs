// Local OpenAI-compatible mock (chat/completions, SSE) for OFFLINE end-to-end tests of the
// instrumentation. No network. Turn 1 -> one bash tool call; after a tool result -> final text.
// Env: MOCK_PORT (0 = random; prints "MOCK_PORT=<n>" on stdout), MOCK_TPS (tokens/s, default 100),
//      MOCK_TTFT_MS (default 80).
import http from "node:http";
const TPS = Number(process.env.MOCK_TPS ?? 100);
const TTFT = Number(process.env.MOCK_TTFT_MS ?? 80);
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const srv = http.createServer(async (req, res) => {
  let body = "";
  for await (const c of req) body += c;
  if (!req.url.includes("chat/completions")) { res.writeHead(404); res.end("{}"); return; }
  let p = {};
  try { p = JSON.parse(body); } catch {}
  const msgs = p.messages ?? [];
  const last = msgs[msgs.length - 1] ?? {};
  const toolTurn = last.role !== "tool";
  res.writeHead(200, { "content-type": "text/event-stream", "x-ratelimit-remaining-requests-minute": "999" });
  const base = { id: "mock-" + Date.now(), object: "chat.completion.chunk", created: Math.floor(Date.now() / 1000), model: p.model ?? "gpt-oss-120b" };
  const send = (o) => res.write("data: " + JSON.stringify({ ...base, ...o }) + "\n\n");
  await sleep(TTFT);
  const dt = 1000 / TPS;
  let n = 0;
  if (toolTurn) {
    send({ choices: [{ index: 0, delta: { role: "assistant", content: "" }, finish_reason: null }] });
    for (const w of "I will list files first .".split(" ")) { send({ choices: [{ index: 0, delta: { content: w + " " }, finish_reason: null }] }); n++; await sleep(dt); }
    send({ choices: [{ index: 0, delta: { tool_calls: [{ index: 0, id: "call_mock1", type: "function", function: { name: "bash", arguments: "" } }] }, finish_reason: null }] });
    for (const a of ['{"command":', '"sleep 0.2 && ', 'echo hi"}']) { send({ choices: [{ index: 0, delta: { tool_calls: [{ index: 0, function: { arguments: a } }] }, finish_reason: null }] }); n++; await sleep(dt); }
    send({ choices: [{ index: 0, delta: {}, finish_reason: "tool_calls" }] });
  } else {
    send({ choices: [{ index: 0, delta: { role: "assistant", content: "" }, finish_reason: null }] });
    for (const w of "The command printed hi . Done .".split(" ")) { send({ choices: [{ index: 0, delta: { content: w + " " }, finish_reason: null }] }); n++; await sleep(dt); }
    send({ choices: [{ index: 0, delta: {}, finish_reason: "stop" }] });
  }
  send({ choices: [], usage: { prompt_tokens: Math.round(body.length / 4), completion_tokens: n, total_tokens: Math.round(body.length / 4) + n } });
  res.write("data: [DONE]\n\n");
  res.end();
});
srv.listen(Number(process.env.MOCK_PORT ?? 0), "127.0.0.1", () => { console.log("MOCK_PORT=" + srv.address().port); });
