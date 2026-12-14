// Proposal 4 core: Streaming read-only speculative tool execution + post-tool file prefetch LRU cache.
import { appendFileSync } from "node:fs";
import type { BashOperations, EditOperations, ReadOperations, WriteOperations } from "@earendil-works/pi-coding-agent";

const SPEC_LOG = process.env.FH_SPEC_LOG || "";
const MAX_PREFETCH_ENTRIES = 32;
const MAX_PREFETCH_BYTES = 256 * 1024;
const MAX_PREFETCH_PER_TOOL = 5;

function slog(entry: Record<string, unknown>) {
  if (!SPEC_LOG) return;
  try {
    appendFileSync(SPEC_LOG, JSON.stringify({ ts_ms: Date.now(), ...entry }) + "\n");
  } catch {}
}

const READONLY_CMDS = new Set([
  "ls", "cat", "head", "tail", "wc", "grep", "egrep", "fgrep", "rg", "find",
  "stat", "file", "pwd", "which", "type", "uname", "id", "whoami", "env",
  "printenv", "echo", "printf", "sort", "uniq", "cut", "tr", "du", "df", "ps",
  "readlink", "realpath", "basename", "dirname", "strings", "objdump",
  "readelf", "nm", "xxd", "hexdump", "md5sum", "sha256sum", "diff", "cmp", "tree",
]);

const READONLY_GIT_SUB = new Set(["status", "log", "diff", "show", "branch", "rev-parse", "ls-files", "grep"]);

const FORBIDDEN_METACHARS = /[><`\n]|\$\(|\|\s*tee\b|\|\s*xargs\b|;\s*rm\b|&&\s*rm\b/;

export function isReadOnlyBash(cmd: string): boolean {
  const s = (cmd || "").trim();
  if (!s || s.length > 500) return false;
  if (FORBIDDEN_METACHARS.test(s)) return false;
  // Split on pipes, &&, ||, ;
  const segments = s.split(/\s*(?:&&|\|\||;|\|)\s*/);
  for (const seg of segments) {
    const trimmed = seg.trim();
    if (!trimmed) continue;
    const tokens = trimmed.split(/\s+/);
    let idx = 0;
    // Skip leading VAR=val assignments
    while (idx < tokens.length && /^[A-Za-z_][A-Za-z0-9_]*=/.test(tokens[idx])) idx++;
    if (idx >= tokens.length) continue;
    const bin = tokens[idx].split("/").pop() || "";
    if (bin === "git") {
      const sub = tokens[idx + 1] || "";
      if (!READONLY_GIT_SUB.has(sub)) return false;
      continue;
    }
    if (bin === "sed") {
      // Allow only `sed -n` without `-i`
      if (tokens.includes("-i") || !tokens.includes("-n")) return false;
      continue;
    }
    if (bin === "find") {
      if (tokens.includes("-delete") || tokens.includes("-exec") || tokens.includes("-execdir")) return false;
      continue;
    }
    if (!READONLY_CMDS.has(bin)) return false;
  }
  return true;
}

export function extractPartialReadPath(partialJson: string): string | null {
  const m = /"path"\s*:\s*"((?:[^"\\]|\\.)*)"/.exec(partialJson);
  if (!m) return null;
  try {
    return JSON.parse(`"${m[1]}"`);
  } catch {
    return null;
  }
}

export function extractPrefetchCandidates(outputText: string, rcwd: string, maxCount = MAX_PREFETCH_PER_TOOL): string[] {
  const out: string[] = [];
  const seen = new Set<string>();
  const lines = (outputText || "").split(/\r?\n/).slice(0, 120);
  const normBase = rcwd.replace(/\/$/, "");
  for (const rawLine of lines) {
    const line = rawLine.trim();
    if (!line) continue;
    // Match grep/rg style path:line:... or bare relative/absolute path tokens
    const colonMatch = /^([./A-Za-z0-9_@-][./A-Za-z0-9_@+-]*\.[A-Za-z0-9]{1,10}):\d+:/.exec(line);
    const bareMatch = /^(?:\.\/|\/)([A-Za-z0-9_@.-]+(?:\/[A-Za-z0-9_@.-]+)*\.[A-Za-z0-9]{1,10})$/.exec(line);
    const relFileMatch = /^([A-Za-z0-9_.-]+(?:\/[A-Za-z0-9_@.-]+)+\.[A-Za-z0-9]{1,10})$/.exec(line);
    let cand = colonMatch?.[1] ?? (bareMatch ? line : null) ?? relFileMatch?.[1] ?? null;
    if (!cand) continue;
    if (cand.startsWith("http://") || cand.startsWith("https://")) continue;
    if (cand.endsWith("/")) continue;
    if (cand.startsWith("./")) cand = cand.slice(2);
    const abs = cand.startsWith("/") ? cand : `${normBase}/${cand}`;
    if (!seen.has(abs)) {
      seen.add(abs);
      out.push(abs);
      if (out.length >= maxCount) break;
    }
  }
  return out;
}

interface SpecReadEntry {
  startedAt: number;
  promise: Promise<Buffer>;
  source: "stream_delta" | "toolcall_end";
}

interface SpecBashEntry {
  startedAt: number;
  chunks: Buffer[];
  listeners: Set<(c: Buffer) => void>;
  promise: Promise<{ exitCode: number | null }>;
}

export function attachSpeculation(
  pi: any,
  localCwd: string,
  rcwd: string,
  rawOps: {
    readOps: ReadOperations;
    writeOps: WriteOperations;
    editOps: EditOperations;
    bashOps: BashOperations;
  },
) {
  const toRemote = (p: string) =>
    p === localCwd ? rcwd : p.startsWith(localCwd + "/") ? rcwd.replace(/\/$/, "") + p.slice(localCwd.length) : p;

  const prefetchCache = new Map<string, Buffer>(); // LRU by insertion order, keyed by remote path
  const specReads = new Map<string, SpecReadEntry>(); // keyed by remote path
  const specBash = new Map<string, SpecBashEntry>(); // keyed by toolCallId
  const streamPartial = new Map<number, { toolName: string; id: string; buf: string; launched: boolean }>();
  let messageHasMutation = false;

  const invalidateAll = (reason: string) => {
    if (prefetchCache.size > 0 || specReads.size > 0 || specBash.size > 0) {
      slog({ event: "invalidate", reason, cleared_prefetch: prefetchCache.size, cleared_reads: specReads.size });
    }
    prefetchCache.clear();
    specReads.clear();
    specBash.clear();
  };

  const setPrefetch = (remotePath: string, buf: Buffer) => {
    if (buf.length > MAX_PREFETCH_BYTES) return;
    if (prefetchCache.has(remotePath)) prefetchCache.delete(remotePath);
    prefetchCache.set(remotePath, buf);
    while (prefetchCache.size > MAX_PREFETCH_ENTRIES) {
      const oldest = prefetchCache.keys().next().value;
      if (oldest !== undefined) prefetchCache.delete(oldest);
      else break;
    }
  };

  const launchSpecRead = (rawPath: string, source: "stream_delta" | "toolcall_end") => {
    if (messageHasMutation || !rawPath) return;
    const rp = toRemote(rawPath);
    if (prefetchCache.has(rp) || specReads.has(rp)) return;
    const startedAt = performance.now();
    const promise = rawOps.readOps.readFile(rawPath);
    promise.catch(() => {
      specReads.delete(rp);
    });
    specReads.set(rp, { startedAt, promise, source });
    slog({ event: "spec_launch_read", path: rp, source });
  };

  const launchSpecBash = (toolCallId: string, command: string) => {
    if (messageHasMutation || !toolCallId || !isReadOnlyBash(command)) return;
    if (specBash.has(toolCallId)) return;
    const startedAt = performance.now();
    const chunks: Buffer[] = [];
    const listeners = new Set<(c: Buffer) => void>();
    const promise = rawOps.bashOps.exec(command, localCwd, {
      onData: (c: Buffer) => {
        chunks.push(c);
        for (const fn of listeners) fn(c);
      },
    });
    promise.catch(() => {});
    specBash.set(toolCallId, { startedAt, chunks, listeners, promise });
    slog({ event: "spec_launch_bash", toolCallId, command: command.slice(0, 120) });
  };

  pi.on("message_start", async (event: any) => {
    if (event?.message?.role === "assistant") {
      streamPartial.clear();
      specReads.clear();
      specBash.clear();
      messageHasMutation = false;
    }
  });

  pi.on("message_update", async (event: any) => {
    const ev = event?.assistantMessageEvent;
    if (!ev || !ev.type) return;
    if (ev.type === "toolcall_start") {
      const name = ev.toolName || "";
      if (name === "write" || name === "edit") {
        messageHasMutation = true;
      }
      streamPartial.set(ev.contentIndex, { toolName: name, id: ev.id || "", buf: "", launched: false });
    } else if (ev.type === "toolcall_delta") {
      const st = streamPartial.get(ev.contentIndex);
      if (!st) return;
      st.buf += ev.delta || "";
      if (st.toolName === "read" && !st.launched && !messageHasMutation) {
        const p = extractPartialReadPath(st.buf);
        if (p) {
          st.launched = true;
          launchSpecRead(p, "stream_delta");
        }
      }
    } else if (ev.type === "toolcall_end") {
      const tc = ev.toolCall;
      const name = tc?.name || streamPartial.get(ev.contentIndex)?.toolName || "";
      const args = tc?.arguments || {};
      if (name === "write" || name === "edit") {
        messageHasMutation = true;
      } else if (name === "read" && typeof args.path === "string") {
        launchSpecRead(args.path, "toolcall_end");
      } else if (name === "bash" && typeof args.command === "string") {
        if (!isReadOnlyBash(args.command)) messageHasMutation = true;
        else if (tc?.id) launchSpecBash(tc.id, args.command);
      }
    }
  });

  pi.on("tool_result", async (event: any) => {
    if (event.toolName === "write" || event.toolName === "edit") {
      invalidateAll(event.toolName);
      return;
    }
    if (event.toolName === "bash") {
      const cmd = event.input?.command ?? "";
      if (!isReadOnlyBash(cmd)) {
        invalidateAll("mutating_bash");
        return;
      }
      const txt = (event.content || [])
        .filter((c: any) => c?.type === "text" && typeof c.text === "string")
        .map((c: any) => c.text)
        .join("\n");
      const candidates = extractPrefetchCandidates(txt, rcwd, MAX_PREFETCH_PER_TOOL);
      for (const absPath of candidates) {
        if (prefetchCache.has(absPath) || specReads.has(absPath)) continue;
        slog({ event: "prefetch_launch", path: absPath });
        rawOps.readOps
          .readFile(absPath)
          .then((buf) => {
            setPrefetch(absPath, buf);
            slog({ event: "prefetch_ready", path: absPath, bytes: buf.length });
          })
          .catch(() => {});
      }
    } else if (event.toolName === "warm_search" || event.toolName === "codemode") {
      const txt = (event.content || [])
        .filter((c: any) => c?.type === "text" && typeof c.text === "string")
        .map((c: any) => c.text)
        .join("\n");
      const candidates = extractPrefetchCandidates(txt, rcwd, MAX_PREFETCH_PER_TOOL);
      for (const absPath of candidates) {
        if (prefetchCache.has(absPath) || specReads.has(absPath)) continue;
        rawOps.readOps
          .readFile(absPath)
          .then((buf) => {
            setPrefetch(absPath, buf);
            slog({ event: "prefetch_ready", path: absPath, bytes: buf.length, from: event.toolName });
          })
          .catch(() => {});
      }
    }
  });

  const readOps: ReadOperations = {
    async readFile(p: string) {
      const rp = toRemote(p);
      const spec = specReads.get(rp);
      if (spec) {
        specReads.delete(rp);
        try {
          const buf = await spec.promise;
          slog({
            event: "spec_hit_read",
            path: rp,
            source: spec.source,
            overlapped_ms: +(performance.now() - spec.startedAt).toFixed(3),
            bytes: buf.length,
          });
          setPrefetch(rp, buf);
          return buf;
        } catch {
          // Fall back to direct read if speculative read failed
        }
      }
      const cached = prefetchCache.get(rp);
      if (cached !== undefined) {
        prefetchCache.delete(rp);
        prefetchCache.set(rp, cached);
        slog({ event: "prefetch_hit_read", path: rp, bytes: cached.length });
        return cached;
      }
      return rawOps.readOps.readFile(p);
    },
    async access(p: string) {
      const rp = toRemote(p);
      if (prefetchCache.has(rp)) return;
      const spec = specReads.get(rp);
      if (spec) {
        try {
          await spec.promise;
          return;
        } catch {
          // fall through to real access check
        }
      }
      return rawOps.readOps.access(p);
    },
    detectImageMimeType: rawOps.readOps.detectImageMimeType,
  };

  const writeOps: WriteOperations = {
    async writeFile(p, c) {
      invalidateAll("writeFile");
      return rawOps.writeOps.writeFile(p, c);
    },
    mkdir: rawOps.writeOps.mkdir,
  };

  const editOps: EditOperations = {
    readFile: rawOps.editOps.readFile,
    access: rawOps.editOps.access,
    async writeFile(p, c) {
      invalidateAll("editFile");
      return rawOps.editOps.writeFile(p, c);
    },
  };

  const bashOps: BashOperations = {
    async exec(command, cwd, opts, toolCallId?: string) {
      // Match by toolCallId if supplied, else check any matching active specBash entry
      if (toolCallId && specBash.has(toolCallId)) {
        const entry = specBash.get(toolCallId)!;
        specBash.delete(toolCallId);
        for (const ch of entry.chunks) opts.onData(ch);
        entry.listeners.add(opts.onData);
        try {
          const res = await entry.promise;
          slog({
            event: "spec_hit_bash",
            toolCallId,
            overlapped_ms: +(performance.now() - entry.startedAt).toFixed(3),
          });
          return res;
        } finally {
          entry.listeners.delete(opts.onData);
        }
      }
      if (!isReadOnlyBash(command)) {
        invalidateAll("mutating_bash_exec");
      }
      return rawOps.bashOps.exec(command, cwd, opts);
    },
  };

  return {
    readOps,
    writeOps,
    editOps,
    bashOps,
    consumeSpecBash(toolCallId: string) {
      return specBash.get(toolCallId);
    },
  };
}
