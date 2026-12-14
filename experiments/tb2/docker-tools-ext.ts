// Route pi 1.7.0's built-in read/bash/edit/write tools into a running Terminal-Bench task container
// via `docker exec`. pi itself stays on the host and unmodified; tool schemas/descriptions are the
// built-ins' own (spread from createXTool), only the operations backend changes (pattern: pi's
// examples/extensions/ssh.ts). Host env is NOT forwarded into the container (keeps the API key out).
// Env: FH_CONTAINER (container name), FH_REMOTE_CWD (container working dir, the image WORKDIR).
import { spawn } from "node:child_process";
import { appendFileSync } from "node:fs";
import {
  type BashOperations, createBashTool, createEditTool, createReadTool, createWriteTool,
  type EditOperations, type ReadOperations, type WriteOperations,
} from "@earendil-works/pi-coding-agent";

const CTR = process.env.FH_CONTAINER ?? "";
const RCWD = process.env.FH_REMOTE_CWD || "/";
// FH_DEXEC_LOG (added 2026-11-30, OpenRouter re-route): optional append-only JSONL audit of every docker exec this
// extension issues (ts, container, op, first 160 chars of the command). Observability only; nothing sent to the model changes.
const DLOG = process.env.FH_DEXEC_LOG || "";
function dlog(op: string, what: string) {
  if (!DLOG) return;
  try { appendFileSync(DLOG, JSON.stringify({ ts_ms: Date.now(), container: CTR, op, cmd: what.slice(0, 160) }) + "\n"); } catch {}
}

function dexec(args: string[], input?: Buffer | string): Promise<Buffer> {
  dlog("exec", args.join(" "));
  return new Promise((resolve, reject) => {
    const child = spawn("docker", ["exec", ...(input !== undefined ? ["-i"] : []), CTR, ...args],
      { stdio: [input !== undefined ? "pipe" : "ignore", "pipe", "pipe"] });
    const out: Buffer[] = []; const err: Buffer[] = [];
    child.stdout!.on("data", (d) => out.push(d));
    child.stderr!.on("data", (d) => err.push(d));
    child.on("error", reject);
    child.on("close", (code) => code === 0 ? resolve(Buffer.concat(out))
      : reject(new Error(Buffer.concat(err).toString().trim() || `docker exec failed (${code})`)));
    if (input !== undefined) { child.stdin!.end(input); }
  });
}

export default function (pi: any) {
  const localCwd = process.cwd();
  const toRemote = (p: string) => p === localCwd ? RCWD : p.startsWith(localCwd + "/") ? RCWD + p.slice(localCwd.length) : p;
  const readOps: ReadOperations = {
    readFile: (p) => dexec(["cat", "--", toRemote(p)]),
    access: (p) => dexec(["test", "-r", toRemote(p)]).then(() => {}),
    detectImageMimeType: async (p) => {
      const ext = toRemote(p).toLowerCase().split(".").pop();
      return ({ png: "image/png", jpg: "image/jpeg", jpeg: "image/jpeg", gif: "image/gif", webp: "image/webp" } as any)[ext ?? ""] ?? null;
    },
  };
  const writeOps: WriteOperations = {
    writeFile: (p, content) => dexec(["sh", "-c", 'cat > "$1"', "_", toRemote(p)], content).then(() => {}),
    mkdir: (d) => dexec(["mkdir", "-p", toRemote(d)]).then(() => {}),
  };
  const editOps: EditOperations = { readFile: readOps.readFile, access: readOps.access, writeFile: writeOps.writeFile };
  const bashOps: BashOperations = {
    exec: (command, cwd, { onData, signal, timeout }) => { dlog("bash", command); return new Promise((resolve, reject) => {
      const child = spawn("docker", ["exec", "-w", toRemote(cwd), CTR, "bash", "-lc", command],
        { stdio: ["ignore", "pipe", "pipe"] });
      let timedOut = false;
      const timer = timeout ? setTimeout(() => { timedOut = true; child.kill(); }, timeout * 1000) : undefined;
      child.stdout.on("data", onData); child.stderr.on("data", onData);
      const onAbort = () => child.kill();
      signal?.addEventListener("abort", onAbort, { once: true });
      child.on("error", (e) => { if (timer) clearTimeout(timer); reject(e); });
      child.on("close", (code) => {
        if (timer) clearTimeout(timer);
        signal?.removeEventListener("abort", onAbort);
        if (signal?.aborted) reject(new Error("aborted"));
        else if (timedOut) reject(new Error(`timeout:${timeout}`));
        else resolve({ exitCode: code });
      });
    }); },
  };
  const lr = createReadTool(localCwd), lw = createWriteTool(localCwd), le = createEditTool(localCwd), lb = createBashTool(localCwd);
  pi.registerTool({ ...lr, async execute(id: any, p: any, s: any, u: any) {
    return createReadTool(localCwd, { operations: readOps }).execute(id, p, s, u); } });
  pi.registerTool({ ...lw, async execute(id: any, p: any, s: any, u: any) {
    return createWriteTool(localCwd, { operations: writeOps }).execute(id, p, s, u); } });
  pi.registerTool({ ...le, async execute(id: any, p: any, s: any, u: any) {
    return createEditTool(localCwd, { operations: editOps }).execute(id, p, s, u); } });
  pi.registerTool({ ...lb, async execute(id: any, p: any, s: any, u: any) {
    return createBashTool(localCwd, { operations: bashOps }).execute(id, p, s, u); } });
  pi.on("user_bash", () => ({ operations: bashOps }));
  pi.on("before_agent_start", async (event: any) => {
    const a = `Current working directory: ${localCwd}`, b = `Current working directory: ${RCWD}`;
    return { systemPrompt: event.systemPrompt.includes(a) ? event.systemPrompt.replace(a, b) : `${event.systemPrompt}\n\n${b}` };
  });
}
