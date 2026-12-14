// Combined container backend for opt_all (P2 non-blocking + P3 warm daemon/cache/index + P4 speculate/prefetch + P6 RPC).
// Paired in run_task.sh with codemode.mode="only" + opt1-codemode-ext.ts + opt7-compact-ext.ts + PROXY_KEEPALIVE_OPT=1.
import { createEditTool, createReadTool, createWriteTool } from "@earendil-works/pi-coding-agent";
import { Type } from "typebox";
import { registerNonBlockingBash } from "./async_jobs.ts";
import { ContainerClient } from "./container_client.ts";
import { attachSpeculation, isReadOnlyBash } from "./speculate_core.ts";

export default function (pi: any) {
  const localCwd = process.cwd();
  const rcwd = process.env.FH_REMOTE_CWD || "/";
  const client = new ContainerClient({
    localCwd,
    persistentBash: true,
    warmCache: true,
    warmIndex: true,
  });
  const raw = client.getOperations();
  const { readOps, writeOps, editOps, bashOps } = attachSpeculation(pi, localCwd, rcwd, raw);

  const lr = createReadTool(localCwd);
  const lw = createWriteTool(localCwd);
  const le = createEditTool(localCwd);

  pi.registerTool({
    ...lr,
    async execute(id: any, p: any, s: any, u: any) {
      return createReadTool(localCwd, { operations: readOps }).execute(id, p, s, u);
    },
  });
  pi.registerTool({
    ...lw,
    async execute(id: any, p: any, s: any, u: any) {
      return createWriteTool(localCwd, { operations: writeOps }).execute(id, p, s, u);
    },
  });
  pi.registerTool({
    ...le,
    async execute(id: any, p: any, s: any, u: any) {
      return createEditTool(localCwd, { operations: editOps }).execute(id, p, s, u);
    },
  });

  // Register bash (with auto-detach >3s) + bash_start/status/wait/kill on top of speculative/warm bashOps
  registerNonBlockingBash(pi, localCwd, bashOps, {
    onMutatingBash: (cmd) => {
      if (!isReadOnlyBash(cmd)) {
        // ContainerClient also invalidates its own file cache & search index; nothing extra needed here
      }
    },
  });

  pi.registerTool({
    name: "warm_search",
    label: "warm_search",
    description: "Fast in-memory search across the workspace text index (instant grep without spawning a process).",
    promptSnippet: "Search workspace files via the warm in-memory index",
    promptGuidelines: [
      "Prefer warm_search over bash grep/rg for fast code or text searches inside the workspace.",
    ],
    parameters: Type.Object({
      query: Type.String({ description: "Substring or regex pattern to search for" }),
      path: Type.Optional(Type.String({ description: "Optional directory/file path prefix filter" })),
      max_results: Type.Optional(Type.Number({ description: "Max matching lines (default 50)" })),
      regex: Type.Optional(Type.Boolean({ description: "Interpret query as regex (default false)" })),
    }),
    async execute(_id: string, params: { query: string; path?: string; max_results?: number; regex?: boolean }) {
      const res = await client.warmSearch(params.query, params.path, params.max_results ?? 50, params.regex ?? false);
      const header = `[warm_search matches=${res.matches.length} indexed_files=${res.indexed_files}${res.truncated ? " (truncated)" : ""}]`;
      const text = res.matches.length > 0 ? `${header}\n${res.matches.join("\n")}` : `${header}\n(no matches)`;
      return {
        content: [{ type: "text", text }],
        details: { matches: res.matches.length, indexed_files: res.indexed_files, truncated: res.truncated },
      };
    },
  });

  pi.on("session_start", async () => {
    void client.ensureStarted().catch(() => {});
  });
  pi.on("session_shutdown", async () => {
    await client.shutdown();
  });
  pi.on("user_bash", () => ({ operations: bashOps }));
  pi.on("before_agent_start", async (event: any) => {
    const a = `Current working directory: ${localCwd}`;
    const b = `Current working directory: ${rcwd}`;
    return {
      systemPrompt: event.systemPrompt.includes(a) ? event.systemPrompt.replace(a, b) : `${event.systemPrompt}\n\n${b}`,
    };
  });
}
