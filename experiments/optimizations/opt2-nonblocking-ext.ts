// Proposal 2: Non-blocking tools (auto-detach long bash >3s + bash_start/status/wait/kill + event steer).
// Replaces docker-tools-ext.ts for opt2_nonblocking. Must load before timing-ext.ts.
import { createEditTool, createReadTool, createWriteTool } from "@earendil-works/pi-coding-agent";
import { registerNonBlockingBash } from "./async_jobs.ts";
import { createDockerOps } from "./docker_ops.ts";

export default function (pi: any) {
  const localCwd = process.cwd();
  const { readOps, writeOps, editOps, bashOps, rcwd } = createDockerOps(localCwd);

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

  registerNonBlockingBash(pi, localCwd, bashOps);

  pi.on("user_bash", () => ({ operations: bashOps }));
  pi.on("before_agent_start", async (event: any) => {
    const a = `Current working directory: ${localCwd}`;
    const b = `Current working directory: ${rcwd}`;
    return {
      systemPrompt: event.systemPrompt.includes(a) ? event.systemPrompt.replace(a, b) : `${event.systemPrompt}\n\n${b}`,
    };
  });
}
