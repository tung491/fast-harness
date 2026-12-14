// Shared direct `docker exec` backend matching experiments/tb2/docker-tools-ext.ts.
// Used by standalone opt2_nonblocking and opt4_speculate so they isolate their mechanisms from P3/P6's daemon.
import { spawn } from "node:child_process";
import { appendFileSync } from "node:fs";
import type { BashOperations, EditOperations, ReadOperations, WriteOperations } from "@earendil-works/pi-coding-agent";

export function createDockerOps(localCwd: string, ctr = process.env.FH_CONTAINER ?? "", rcwd = process.env.FH_REMOTE_CWD || "/") {
  const dlogPath = process.env.FH_DEXEC_LOG || "";
  const dlog = (op: string, what: string) => {
    if (!dlogPath) return;
    try {
      appendFileSync(dlogPath, JSON.stringify({ ts_ms: Date.now(), container: ctr, op, cmd: what.slice(0, 160) }) + "\n");
    } catch {}
  };
  const toRemote = (p: string) =>
    p === localCwd ? rcwd : p.startsWith(localCwd + "/") ? rcwd.replace(/\/$/, "") + p.slice(localCwd.length) : p;

  const dexec = (args: string[], input?: Buffer | string): Promise<Buffer> => {
    dlog("exec", args.join(" "));
    return new Promise((resolve, reject) => {
      const child = spawn("docker", ["exec", ...(input !== undefined ? ["-i"] : []), ctr, ...args], {
        stdio: [input !== undefined ? "pipe" : "ignore", "pipe", "pipe"],
      });
      const out: Buffer[] = [];
      const err: Buffer[] = [];
      child.stdout!.on("data", (d) => out.push(d));
      child.stderr!.on("data", (d) => err.push(d));
      child.on("error", reject);
      child.on("close", (code) =>
        code === 0
          ? resolve(Buffer.concat(out))
          : reject(new Error(Buffer.concat(err).toString().trim() || `docker exec failed (${code})`)),
      );
      if (input !== undefined) child.stdin!.end(input);
    });
  };

  const readOps: ReadOperations = {
    readFile: (p) => dexec(["cat", "--", toRemote(p)]),
    access: (p) => dexec(["test", "-r", toRemote(p)]).then(() => {}),
    detectImageMimeType: async (p) => {
      const ext = toRemote(p).toLowerCase().split(".").pop();
      return ({ png: "image/png", jpg: "image/jpeg", jpeg: "image/jpeg", gif: "image/gif", webp: "image/webp" } as any)[
        ext ?? ""
      ] ?? null;
    },
  };
  const writeOps: WriteOperations = {
    writeFile: (p, content) => dexec(["sh", "-c", 'cat > "$1"', "_", toRemote(p)], content).then(() => {}),
    mkdir: (d) => dexec(["mkdir", "-p", toRemote(d)]).then(() => {}),
  };
  const editOps: EditOperations = {
    readFile: readOps.readFile,
    access: readOps.access,
    writeFile: writeOps.writeFile,
  };
  const bashOps: BashOperations = {
    exec: (command, cwd, { onData, signal, timeout }) => {
      dlog("bash", command);
      return new Promise((resolve, reject) => {
        const child = spawn("docker", ["exec", "-w", toRemote(cwd), ctr, "bash", "-lc", command], {
          stdio: ["ignore", "pipe", "pipe"],
        });
        let timedOut = false;
        const timer = timeout ? setTimeout(() => { timedOut = true; child.kill(); }, timeout * 1000) : undefined;
        child.stdout.on("data", onData);
        child.stderr.on("data", onData);
        const onAbort = () => child.kill();
        signal?.addEventListener("abort", onAbort, { once: true });
        child.on("error", (e) => {
          if (timer) clearTimeout(timer);
          reject(e);
        });
        child.on("close", (code) => {
          if (timer) clearTimeout(timer);
          signal?.removeEventListener("abort", onAbort);
          if (signal?.aborted) reject(new Error("aborted"));
          else if (timedOut) reject(new Error(`timeout:${timeout}`));
          else resolve({ exitCode: code });
        });
      });
    },
  };
  return { readOps, writeOps, editOps, bashOps, toRemote, rcwd };
}
