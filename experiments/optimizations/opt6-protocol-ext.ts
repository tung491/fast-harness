// Proposal 6 (live harness half): Minimal single-connection container RPC worker (no persistent shell/index)
// paired with proxy keep-alive + TLS pre-warm (PROXY_KEEPALIVE_OPT=1).
// Replaces docker-tools-ext.ts for opt6_protocol. Must load before timing-ext.ts.
import { createBashTool, createEditTool, createReadTool, createWriteTool } from "@earendil-works/pi-coding-agent";
import { ContainerClient } from "./container_client.ts";

export default function (pi: any) {
  const localCwd = process.cwd();
  const rcwd = process.env.FH_REMOTE_CWD || "/";
  const client = new ContainerClient({
    localCwd,
    persistentBash: false,
    warmCache: false,
    warmIndex: false,
  });
  const { readOps, writeOps, editOps, bashOps } = client.getOperations();

  const lr = createReadTool(localCwd);
  const lw = createWriteTool(localCwd);
  const le = createEditTool(localCwd);
  const lb = createBashTool(localCwd);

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
  pi.registerTool({
    ...lb,
    async execute(id: any, p: any, s: any, u: any) {
      return createBashTool(localCwd, { operations: bashOps }).execute(id, p, s, u);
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
