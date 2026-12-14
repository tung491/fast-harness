// Persistent single-connection container RPC client (Proposals #3 & #6).
// Spawns ONE `docker exec -i` running container_daemon.py (with pure-dexec fallback if python3 is missing).
// Supports FH_LOCAL_DAEMON=1 for sandboxed unit testing without Docker.
import { type ChildProcess, spawn } from "node:child_process";
import { appendFileSync, readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import type { BashOperations, EditOperations, ReadOperations, WriteOperations } from "@earendil-works/pi-coding-agent";

const HERE = dirname(fileURLToPath(import.meta.url));
const DAEMON_PY = join(HERE, "container_daemon.py");
const DAEMON_SH = join(HERE, "container_daemon.sh");

export interface ContainerBackendOptions {
  container?: string;
  remoteCwd?: string;
  localCwd: string;
  persistentBash?: boolean;
  warmCache?: boolean;
  warmIndex?: boolean;
  dexecLogPath?: string;
  warmLogPath?: string;
}

interface PendingReq {
  resolve: (msg: any) => void;
  reject: (err: Error) => void;
  onData?: (chunk: Buffer) => void;
}

export class ContainerClient {
  private readonly ctr: string;
  private readonly rcwd: string;
  private readonly localCwd: string;
  private readonly persistentBash: boolean;
  private readonly warmCache: boolean;
  private readonly warmIndex: boolean;
  private readonly dexecLogPath: string;
  private readonly warmLogPath: string;

  private proc: ChildProcess | null = null;
  private startPromise: Promise<void> | null = null;
  private fallbackDirect = false;
  private shellMode = false;
  private shellBusy = false;
  private closed = false;
  private nextId = 1;
  private stdoutBuf = "";
  private pending = new Map<number, PendingReq>();

  constructor(opts: ContainerBackendOptions) {
    this.ctr = opts.container ?? process.env.FH_CONTAINER ?? "";
    this.rcwd = opts.remoteCwd ?? process.env.FH_REMOTE_CWD ?? "/";
    this.localCwd = opts.localCwd;
    this.persistentBash = opts.persistentBash ?? false;
    this.warmCache = opts.warmCache ?? false;
    this.warmIndex = opts.warmIndex ?? false;
    this.dexecLogPath = opts.dexecLogPath ?? process.env.FH_DEXEC_LOG ?? "";
    this.warmLogPath = opts.warmLogPath ?? process.env.FH_WARM_LOG ?? "";
  }

  toRemote(p: string): string {
    if (p === this.localCwd) return this.rcwd;
    if (p.startsWith(this.localCwd + "/")) return this.rcwd.replace(/\/$/, "") + p.slice(this.localCwd.length);
    return p;
  }

  private dlog(op: string, what: string) {
    if (!this.dexecLogPath) return;
    try {
      appendFileSync(
        this.dexecLogPath,
        JSON.stringify({ ts_ms: Date.now(), container: this.ctr, op, cmd: what.slice(0, 160) }) + "\n",
      );
    } catch {}
  }

  private wlog(entry: Record<string, unknown>) {
    if (!this.warmLogPath) return;
    try {
      appendFileSync(this.warmLogPath, JSON.stringify({ ts_ms: Date.now(), ...entry }) + "\n");
    } catch {}
  }

  private directExec(args: string[], input?: Buffer | string): Promise<Buffer> {
    this.dlog("exec", args.join(" "));
    return new Promise((resolve, reject) => {
      const child = spawn(
        "docker",
        ["exec", ...(input !== undefined ? ["-i"] : []), this.ctr, ...args],
        { stdio: [input !== undefined ? "pipe" : "ignore", "pipe", "pipe"] },
      );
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
  }

  async ensureStarted(): Promise<void> {
    if (this.fallbackDirect || this.closed) return;
    if (this.startPromise) return this.startPromise;
    if (this.proc && this.proc.exitCode === null) return;

    this.startPromise = (async () => {
      const t0 = performance.now();
      const daemonSource = readFileSync(DAEMON_PY, "utf8");
      const daemonB64 = Buffer.from(daemonSource, "utf8").toString("base64");
      const shellSource = readFileSync(DAEMON_SH, "utf8");
      const shellB64 = Buffer.from(shellSource, "utf8").toString("base64");
      const useLocal = process.env.FH_LOCAL_DAEMON === "1";

      let child: ChildProcess;
      if (useLocal) {
        child = spawn("python3", ["-u", DAEMON_PY, this.rcwd], {
          env: {
            ...process.env,
            FH_REMOTE_CWD: this.rcwd,
            FH_WARM_CACHE: this.warmCache ? "1" : "0",
            FH_WARM_INDEX: this.warmIndex ? "1" : "0",
          },
          stdio: ["pipe", "pipe", "pipe"],
        });
      } else {
        // Single docker exec -i session: python3 daemon if available, else POSIX sh daemon
        const bootCmd =
          `if command -v python3 >/dev/null 2>&1; then ` +
          `printf '%s' '${daemonB64}' | base64 -d > /tmp/.fh_daemon.py && ` +
          `FH_REMOTE_CWD=${JSON.stringify(this.rcwd)} ` +
          `FH_WARM_CACHE=${this.warmCache ? "1" : "0"} ` +
          `FH_WARM_INDEX=${this.warmIndex ? "1" : "0"} ` +
          `exec python3 -u /tmp/.fh_daemon.py ${JSON.stringify(this.rcwd)}; ` +
          `else printf '%s' '${shellB64}' | base64 -d > /tmp/.fh_daemon.sh && ` +
          `exec sh /tmp/.fh_daemon.sh ${JSON.stringify(this.rcwd)}; fi`;
        this.dlog("daemon_start", "persistent container_daemon");
        child = spawn("docker", ["exec", "-i", this.ctr, "sh", "-c", bootCmd], {
          stdio: ["pipe", "pipe", "pipe"],
        });
      }

      this.proc = child;
      this.stdoutBuf = "";

      child.stdout!.on("data", (chunk: Buffer) => {
        const text = chunk.toString("utf8");
        if (text.includes("__FH_NO_PYTHON3__")) {
          this.fallbackDirect = true;
          this.wlog({ op: "daemon_fallback", reason: "no_python3" });
          return;
        }
        this.stdoutBuf += text;
        let idx = this.stdoutBuf.indexOf("\n");
        while (idx !== -1) {
          const line = this.stdoutBuf.slice(0, idx).trim();
          this.stdoutBuf = this.stdoutBuf.slice(idx + 1);
          if (line) this.handleLine(line);
          idx = this.stdoutBuf.indexOf("\n");
        }
      });

      child.stderr!.on("data", (d: Buffer) => {
        const msg = d.toString("utf8").trim();
        if (msg) this.wlog({ op: "daemon_stderr", msg: msg.slice(0, 240) });
      });

      child.on("close", (code) => {
        for (const [, p] of this.pending) {
          p.reject(new Error(`container daemon exited (${code})`));
        }
        this.pending.clear();
        this.proc = null;
        if (!this.closed && code === 97) {
          this.fallbackDirect = true;
        }
      });

      try {
        const res = await this.rpc("ping", {});
        this.wlog({
          op: "daemon_ready",
          startup_ms: +(performance.now() - t0).toFixed(3),
          indexed_files: res.indexed_files ?? 0,
          index_build_ms: res.index_build_ms ?? 0,
          warm_cache: this.warmCache,
          warm_index: this.warmIndex,
          persistent_bash: this.persistentBash,
        });
      } catch (err: any) {
        this.fallbackDirect = true;
        this.wlog({ op: "daemon_fallback", reason: String(err?.message ?? err) });
      }
    })();

    try {
      await this.startPromise;
    } finally {
      this.startPromise = null;
    }
  }

  private handleLine(line: string) {
    if (!line.startsWith("{")) {
      // Shell fallback protocol: <id> <OK|ERR|BASH> ...
      const parts = line.split(" ");
      const id = Number(parts[0]);
      const kind = parts[1];
      const p = this.pending.get(id);
      if (!p) return;
      this.pending.delete(id);
      this.shellMode = true;
      if (kind === "OK") {
        const b64 = parts[2] || "";
        const txt = b64 ? Buffer.from(b64, "base64").toString("utf8") : "";
        p.resolve({ id, ok: true, b64, matches: txt ? txt.split("\n").filter(Boolean) : [], indexed_files: 0, truncated: false });
      } else if (kind === "BASH") {
        const exitCode = Number(parts[2] ?? "0");
        const b64 = parts[3] || "";
        if (b64 && p.onData) p.onData(Buffer.from(b64, "base64"));
        p.resolve({ id, ok: true, exitCode, persistent_shell: this.persistentBash });
      } else {
        const err = parts[2] ? Buffer.from(parts[2], "base64").toString("utf8") : "shell daemon error";
        p.reject(new Error(err));
      }
      return;
    }
    let msg: any;
    try {
      msg = JSON.parse(line);
    } catch {
      return;
    }
    const p = this.pending.get(msg.id);
    if (!p) return;
    if (msg.stream) {
      if (p.onData && msg.b64) {
        p.onData(Buffer.from(msg.b64, "base64"));
      }
      return;
    }
    this.pending.delete(msg.id);
    if (msg.ok) {
      p.resolve(msg);
    } else {
      p.reject(new Error(msg.error || "daemon rpc error"));
    }
  }

  private encodeLine(id: number, op: string, payload: Record<string, unknown>): string {
    if (!this.shellMode) return JSON.stringify({ id, op, ...payload }) + "\n";
    const b64s = (s: unknown) => Buffer.from(String(s ?? ""), "utf8").toString("base64");
    if (op === "ping" || op === "shutdown") return `${id} ${op}\n`;
    if (op === "read_file" || op === "access" || op === "mkdir") return `${id} ${op} ${b64s(payload.path)}\n`;
    if (op === "write_file") return `${id} write_file ${b64s(payload.path)} ${String(payload.b64 ?? "")}\n`;
    if (op === "warm_search") return `${id} warm_search ${b64s(payload.query)} ${b64s(payload.path ?? "")}\n`;
    if (op === "bash") return `${id} bash ${b64s(payload.command)} ${b64s(payload.cwd ?? "")} ${payload.persistent ? "1" : "0"}\n`;
    return `${id} ${op}\n`;
  }

  private rpc(op: string, payload: Record<string, unknown>, onData?: (chunk: Buffer) => void): Promise<any> {
    if (!this.proc || !this.proc.stdin || this.proc.exitCode !== null) {
      return Promise.reject(new Error("container daemon not running"));
    }
    const id = this.nextId++;
    return new Promise((resolve, reject) => {
      this.pending.set(id, { resolve, reject, onData });
      const line = this.encodeLine(id, op, payload);
      this.proc!.stdin!.write(line, (err) => {
        if (err) {
          this.pending.delete(id);
          reject(err);
        }
      });
    });
  }

  private async rpcWithRetry(
    op: string,
    payload: Record<string, unknown>,
    onData?: (chunk: Buffer) => void,
  ): Promise<{ res: any; reqId?: number }> {
    await this.ensureStarted();
    if (this.fallbackDirect || (this.shellMode && this.shellBusy)) {
      throw new Error("__FALLBACK_DIRECT__");
    }
    const id = this.nextId++;
    if (this.shellMode) this.shellBusy = true;
    return new Promise((resolve, reject) => {
      if (!this.proc || !this.proc.stdin || this.proc.exitCode !== null) {
        if (this.shellMode) this.shellBusy = false;
        reject(new Error("container daemon not running"));
        return;
      }
      this.pending.set(id, {
        resolve: (res) => { if (this.shellMode) this.shellBusy = false; resolve({ res, reqId: id }); },
        reject: (err) => { if (this.shellMode) this.shellBusy = false; reject(err); },
        onData,
      });
      this.proc.stdin.write(this.encodeLine(id, op, payload), (err) => {
        if (err) {
          if (this.shellMode) this.shellBusy = false;
          this.pending.delete(id);
          reject(err);
        }
      });
    });
  }

  async readFile(path: string): Promise<Buffer> {
    const remote = this.toRemote(path);
    const t0 = performance.now();
    try {
      const { res } = await this.rpcWithRetry("read_file", { path: remote });
      const buf = Buffer.from(res.b64 || "", "base64");
      this.wlog({
        op: "read_file",
        path: remote,
        latency_ms: +(performance.now() - t0).toFixed(3),
        cache_hit: Boolean(res.cache_hit),
        bytes: buf.length,
      });
      return buf;
    } catch (e: any) {
      if (e?.message === "__FALLBACK_DIRECT__") {
        return this.directExec(["cat", "--", remote]);
      }
      throw e;
    }
  }

  async access(path: string): Promise<void> {
    const remote = this.toRemote(path);
    const t0 = performance.now();
    try {
      await this.rpcWithRetry("access", { path: remote });
      this.wlog({ op: "access", path: remote, latency_ms: +(performance.now() - t0).toFixed(3) });
    } catch (e: any) {
      if (e?.message === "__FALLBACK_DIRECT__") {
        await this.directExec(["test", "-r", remote]);
        return;
      }
      throw e;
    }
  }

  async writeFile(path: string, content: string | Buffer): Promise<void> {
    const remote = this.toRemote(path);
    const buf = typeof content === "string" ? Buffer.from(content, "utf8") : content;
    const t0 = performance.now();
    try {
      await this.rpcWithRetry("write_file", { path: remote, b64: buf.toString("base64") });
      this.wlog({ op: "write_file", path: remote, latency_ms: +(performance.now() - t0).toFixed(3), bytes: buf.length });
    } catch (e: any) {
      if (e?.message === "__FALLBACK_DIRECT__") {
        await this.directExec(["sh", "-c", 'cat > "$1"', "_", remote], buf);
        return;
      }
      throw e;
    }
  }

  async mkdir(dir: string): Promise<void> {
    const remote = this.toRemote(dir);
    try {
      await this.rpcWithRetry("mkdir", { path: remote });
    } catch (e: any) {
      if (e?.message === "__FALLBACK_DIRECT__") {
        await this.directExec(["mkdir", "-p", remote]);
        return;
      }
      throw e;
    }
  }

  async execBash(
    command: string,
    cwd: string,
    { onData, signal, timeout }: { onData: (data: Buffer) => void; signal?: AbortSignal; timeout?: number },
  ): Promise<{ exitCode: number | null }> {
    const remoteCwd = this.toRemote(cwd);
    const t0 = performance.now();
    await this.ensureStarted();

    if (this.fallbackDirect || (this.shellMode && this.shellBusy)) {
      this.dlog("bash", command);
      return new Promise((resolve, reject) => {
        const child = spawn("docker", ["exec", "-w", remoteCwd, this.ctr, "bash", "-lc", command], {
          stdio: ["ignore", "pipe", "pipe"],
        });
        let timedOut = false;
        const timer = timeout ? setTimeout(() => { timedOut = true; child.kill(); }, timeout * 1000) : undefined;
        child.stdout.on("data", onData);
        child.stderr.on("data", onData);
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
      });
    }

    if (signal?.aborted) throw new Error("aborted");

    const id = this.nextId++;
    const onAbort = () => {
      if (!this.shellMode && this.proc && this.proc.stdin && this.proc.exitCode === null) {
        const killId = this.nextId++;
        this.proc.stdin.write(JSON.stringify({ id: killId, op: "kill", target_id: id }) + "\n");
      }
    };
    signal?.addEventListener("abort", onAbort, { once: true });
    if (this.shellMode) this.shellBusy = true;

    try {
      const res: any = await new Promise((resolve, reject) => {
        if (!this.proc || !this.proc.stdin || this.proc.exitCode !== null) {
          reject(new Error("container daemon not running"));
          return;
        }
        this.pending.set(id, { resolve, reject, onData });
        const line = this.encodeLine(id, "bash", {
          command,
          cwd: remoteCwd,
          timeout: timeout ?? null,
          persistent: this.persistentBash,
        });
        this.proc.stdin.write(line, (err) => {
          if (err) {
            this.pending.delete(id);
            reject(err);
          }
        });
      });
      this.wlog({
        op: "bash",
        latency_ms: +(performance.now() - t0).toFixed(3),
        persistent_shell: Boolean(res.persistent_shell),
        exitCode: res.exitCode ?? null,
      });
      if (signal?.aborted) throw new Error("aborted");
      return { exitCode: res.exitCode ?? 0 };
    } catch (err: any) {
      if (signal?.aborted) throw new Error("aborted");
      throw err;
    } finally {
      if (this.shellMode) this.shellBusy = false;
      signal?.removeEventListener("abort", onAbort);
    }
  }

  async warmSearch(query: string, subPath?: string, maxResults = 50, regex = false): Promise<{
    matches: string[];
    indexed_files: number;
    truncated: boolean;
  }> {
    const remotePath = subPath ? this.toRemote(subPath) : undefined;
    const t0 = performance.now();
    await this.ensureStarted();
    if (this.fallbackDirect) {
      const cmd = `grep -rn ${regex ? "-E" : "-F"} -- ${JSON.stringify(query)} ${JSON.stringify(remotePath || this.rcwd)} | head -n ${maxResults}`;
      const out = await this.directExec(["bash", "-lc", cmd]).catch(() => Buffer.alloc(0));
      const lines = out.toString("utf8").split("\n").filter(Boolean);
      return { matches: lines, indexed_files: 0, truncated: lines.length >= maxResults };
    }
    const { res } = await this.rpcWithRetry("warm_search", {
      query,
      path: remotePath ?? null,
      max_results: maxResults,
      regex,
    });
    this.wlog({
      op: "warm_search",
      latency_ms: +(performance.now() - t0).toFixed(3),
      n_matches: (res.matches || []).length,
      indexed_files: res.indexed_files ?? 0,
    });
    return {
      matches: res.matches ?? [],
      indexed_files: res.indexed_files ?? 0,
      truncated: Boolean(res.truncated),
    };
  }

  async shutdown(): Promise<void> {
    if (this.closed) return;
    this.closed = true;
    if (this.proc && this.proc.stdin && this.proc.exitCode === null) {
      try {
        await Promise.race([
          this.rpc("shutdown", {}),
          new Promise((r) => setTimeout(r, 500)),
        ]);
      } catch {}
      try {
        this.proc.kill();
      } catch {}
    }
    this.proc = null;
  }

  getOperations(): {
    readOps: ReadOperations;
    writeOps: WriteOperations;
    editOps: EditOperations;
    bashOps: BashOperations;
  } {
    const readOps: ReadOperations = {
      readFile: (p) => this.readFile(p),
      access: (p) => this.access(p),
      detectImageMimeType: async (p) => {
        const ext = this.toRemote(p).toLowerCase().split(".").pop();
        return ({ png: "image/png", jpg: "image/jpeg", jpeg: "image/jpeg", gif: "image/gif", webp: "image/webp" } as any)[
          ext ?? ""
        ] ?? null;
      },
    };
    const writeOps: WriteOperations = {
      writeFile: (p, content) => this.writeFile(p, content),
      mkdir: (d) => this.mkdir(d),
    };
    const editOps: EditOperations = {
      readFile: readOps.readFile,
      access: readOps.access,
      writeFile: writeOps.writeFile,
    };
    const bashOps: BashOperations = {
      exec: (command, cwd, opts) => this.execBash(command, cwd, opts),
    };
    return { readOps, writeOps, editOps, bashOps };
  }
}
