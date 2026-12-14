// Step 4 offline mock end-to-end smoke runner across all 7 optimization arms ($0 API cost).
// Runs run_task.sh record sqlite-with-gcov (FH_MODE=mock FH_SKIP_VERIFIER=1) for each arm and verifies:
// - exit_code == 0 and bucket_check_pass == true
// - opt1_codemode & opt_all: 0001.req.json tools == ["codemode"] (mode=only)
// - opt2_nonblocking: auto-detaches >3s bash into async_jobs.jsonl
// - opt3_warm & opt6_protocol: n_container_execs == 1 (plus conn_reused on req >=2 for opt6)
// - opt4_speculate: streaming speculative read hit in speculate_stats.jsonl
// - opt7_compact: output compacted in compact_stats.jsonl
import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import fs from "node:fs";
import http from "node:http";
import path from "node:path";

function runAsync(cmd, args, opts) {
  return new Promise((resolve, reject) => {
    const child = spawn(cmd, args, { ...opts, stdio: ["ignore", "pipe", "pipe"] });
    let stdout = "";
    let stderr = "";
    child.stdout.on("data", (d) => (stdout += d.toString()));
    child.stderr.on("data", (d) => (stderr += d.toString()));
    const timer = setTimeout(() => {
      child.kill("SIGKILL");
      reject(new Error(`timeout running ${cmd} ${args.join(" ")}`));
    }, opts.timeout || 180_000);
    child.on("close", (status) => {
      clearTimeout(timer);
      resolve({ status, stdout, stderr });
    });
  });
}

const ROOT = "/Users/tung491/orca/projects/fast_harness";
const RUN_TASK = path.join(ROOT, "experiments", "tb2", "run_task.sh");
const OUT_BASE = path.join(ROOT, "experiments", "runs", "_mock_proposals_smoke");
fs.rmSync(OUT_BASE, { recursive: true, force: true });
fs.mkdirSync(OUT_BASE, { recursive: true });

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

const srv = http.createServer(async (req, res) => {
  let body = "";
  for await (const c of req) body += c;
  if (req.method === "HEAD") {
    res.writeHead(200);
    res.end();
    return;
  }
  if (!req.url.includes("chat/completions")) {
    res.writeHead(404);
    res.end("{}");
    return;
  }
  const p = JSON.parse(body);
  const msgs = p.messages ?? [];
  const toolNames = (p.tools ?? []).map((t) => t.function?.name);
  const nToolMsgs = msgs.filter((m) => m.role === "tool").length;
  const textOf = (c) => (typeof c === "string" ? c : Array.isArray(c) ? c.map((x) => x?.text || "").join("\n") : "");
  const hasAsyncDone = msgs.some((m) => textOf(m.content).includes("[Async job"));

  res.writeHead(200, { "content-type": "text/event-stream" });
  const base = { id: "mock-" + Date.now(), object: "chat.completion.chunk", created: 1, model: p.model || "gpt-oss-120b" };
  const send = (o) => res.write("data: " + JSON.stringify({ ...base, ...o }) + "\n\n");

  const emitTool = async (id, name, argChunks) => {
    send({ choices: [{ index: 0, delta: { role: "assistant", content: "" }, finish_reason: null }] });
    send({ choices: [{ index: 0, delta: { tool_calls: [{ index: 0, id, type: "function", function: { name, arguments: "" } }] }, finish_reason: null }] });
    for (const ch of argChunks) {
      send({ choices: [{ index: 0, delta: { tool_calls: [{ index: 0, function: { arguments: ch } }] }, finish_reason: null }] });
      await sleep(25);
    }
    send({ choices: [{ index: 0, delta: {}, finish_reason: "tool_calls" }] });
  };
  const emitDone = (txt) => {
    send({ choices: [{ index: 0, delta: { role: "assistant", content: "" }, finish_reason: null }] });
    send({ choices: [{ index: 0, delta: { content: txt }, finish_reason: null }] });
    send({ choices: [{ index: 0, delta: {}, finish_reason: "stop" }] });
  };

  await sleep(30);

  if (toolNames.length === 1 && toolNames[0] === "codemode") {
    if (nToolMsgs === 0) {
      const js = `const r = await tools.bash({command: "seq 1 80 | awk '{print \\"line \\" $1}' && echo ERROR: test_diag"}); return r.output;`;
      await emitTool("call_cm1", "codemode", [JSON.stringify({ code: js })]);
    } else {
      emitDone("Codemode smoke done.");
    }
  } else if (toolNames.includes("bash_start")) {
    if (nToolMsgs === 0 && !hasAsyncDone) {
      await emitTool("call_nb1", "bash", ['{"command":"sleep 3.6 && echo async_ok"}']);
    } else if (!hasAsyncDone) {
      await emitTool("call_nb2", "bash", ['{"command":"echo while_running"}']);
    } else {
      emitDone("Async smoke done.");
    }
  } else if (toolNames.includes("warm_search")) {
    if (nToolMsgs === 0) {
      await emitTool("call_w1", "warm_search", ['{"query":"root"}']);
    } else if (nToolMsgs === 1) {
      await emitTool("call_w2", "bash", ['{"command":"echo warm_bash_ok"}']);
    } else {
      emitDone("Warm smoke done.");
    }
  } else if (toolNames.includes("read_output")) {
    if (nToolMsgs === 0) {
      await emitTool("call_c1", "bash", ['{"command":"seq 1 80 | awk \'{if($1==40) print \\"ERROR: sample\\"; else print \\"line \\" $1}\'"}']);
    } else {
      emitDone("Compact smoke done.");
    }
  } else {
    // opt4_speculate or opt6_protocol
    if (nToolMsgs === 0) {
      // Stream read("/etc/hosts") slowly after "path" closes so toolcall_delta speculates!
      await emitTool("call_s1", "read", ['{"path": "/etc/hosts",', ' "offset": 1,', ' "limit": 5}']);
    } else if (nToolMsgs === 1) {
      await emitTool("call_s2", "bash", ['{"command":"echo second_req_ok"}']);
    } else {
      emitDone("Smoke done.");
    }
  }

  send({ choices: [], usage: { prompt_tokens: 100, completion_tokens: 15, total_tokens: 115 } });
  res.write("data: [DONE]\n\n");
  res.end();
});

await new Promise((r) => srv.listen(0, "127.0.0.1", r));
const port = srv.address().port;

const ARMS = [
  "opt1_codemode",
  "opt2_nonblocking",
  "opt3_warm",
  "opt4_speculate",
  "opt6_protocol",
  "opt7_compact",
  "opt_all",
];

try {
  for (const arm of ARMS) {
    const out = path.join(OUT_BASE, arm);
    const r = await runAsync("bash", [RUN_TASK, "record", "sqlite-with-gcov", out], {
      env: {
        ...process.env,
        FH_ARM: arm,
        FH_MODE: "mock",
        FH_SKIP_VERIFIER: "1",
        FH_UPSTREAM: `http://127.0.0.1:${port}`,
        FH_ASYNC_THRESHOLD_MS: "1500",
      },
      timeout: 180_000,
    });
    assert.equal(r.status, 0, `${arm} failed rc=${r.status}: ${r.stderr}`);
    const ec = fs.readFileSync(path.join(out, "exit_code"), "utf8").trim();
    assert.equal(ec, "0", `${arm} exit_code=${ec}`);
    const summ = JSON.parse(fs.readFileSync(path.join(out, "summary.json"), "utf8"));
    assert.equal(summ.bucket_check_pass, true, `${arm} bucket_check_pass false`);

    const req1 = JSON.parse(fs.readFileSync(path.join(out, "recording", "0001.req.json"), "utf8"));
    const declTools = (req1.tools ?? []).map((t) => t.function?.name);

    if (arm === "opt1_codemode" || arm === "opt_all") {
      assert.deepEqual(declTools, ["codemode"], `${arm} expected only codemode declared, got ${declTools}`);
    }
    if (arm === "opt2_nonblocking") {
      const alog = fs.readFileSync(path.join(out, "async_jobs.jsonl"), "utf8");
      assert.ok(alog.includes('"detached"'), `opt2_nonblocking did not detach: ${alog}`);
    }
    if (arm === "opt3_warm" || arm === "opt6_protocol") {
      assert.equal(summ.n_container_execs, 1, `${arm} n_container_execs=${summ.n_container_execs}`);
    }
    if (arm === "opt6_protocol" || arm === "opt_all") {
      const m2 = JSON.parse(fs.readFileSync(path.join(out, "recording", "0002.meta.json"), "utf8"));
      assert.equal(m2.conn_reused, true, `${arm} 0002 conn_reused=${m2.conn_reused}`);
    }
    if (arm === "opt4_speculate") {
      const slog = fs.readFileSync(path.join(out, "speculate_stats.jsonl"), "utf8");
      assert.ok(slog.includes("spec_hit_read"), `opt4_speculate missing spec_hit_read: ${slog}`);
    }
    if (arm === "opt7_compact" || arm === "opt_all") {
      const clog = fs.readFileSync(path.join(out, "compact_stats.jsonl"), "utf8");
      assert.ok(clog.includes('"compacted"'), `${arm} missing compacted log: ${clog}`);
    }
    console.log("MOCK_SMOKE_PASS", arm, {
      turns: summ.turns,
      reqs: summ.llm_requests,
      execs: summ.n_container_execs,
      declTools,
    });
  }
} finally {
  srv.close();
}
