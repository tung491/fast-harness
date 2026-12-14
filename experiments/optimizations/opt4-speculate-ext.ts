// Proposal 4: Speculate (streaming read-only tool launch + post-tool grep/find/ls file prefetch).
// Replaces docker-tools-ext.ts for opt4_speculate. Must load before timing-ext.ts.
import { createBashTool, createEditTool, createReadTool, createWriteTool } from "@earendil-works/pi-coding-agent";
import { createDockerOps } from "./docker_ops.ts";
import { attachSpeculation } from "./speculate_core.ts";

export default function (pi: any) {
  const localCwd = process.cwd();
  const raw = createDockerOps(localCwd);
  const { readOps, writeOps, editOps, bashOps, consumeSpecBash } = attachSpeculation(pi, localCwd, raw.rcwd, raw);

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
      const wrappedBashOps = {
        exec: (cmd: string, cwd: string, opts: any) => {
          if (consumeSpecBash(id)) {
            return (bashOps as any).exec(cmd, cwd, opts, id);
          }
          return bashOps.exec(cmd, cwd, opts);
        },
      };
      return createBashTool(localCwd, { operations: wrappedBashOps }).execute(id, p, s, u);
    },
  });

  pi.on("user_bash", () => ({ operations: bashOps }));
  pi.on("before_agent_start", async (event: any) => {
    const a = `Current working directory: ${localCwd}`;
    const b = `Current working directory: ${raw.rcwd}`;
    return {
      systemPrompt: event.systemPrompt.includes(a) ? event.systemPrompt.replace(a, b) : `${event.systemPrompt}\n\n${b}`,
    };
  });
}
