// Proposal 2 core: Non-blocking bash execution, auto-detach threshold, job handles, and event delivery.
import { appendFileSync } from "node:fs";
import { createBashTool, type BashOperations } from "@earendil-works/pi-coding-agent";
import { Type } from "typebox";

const DEFAULT_THRESHOLD_MS = Number(process.env.FH_ASYNC_THRESHOLD_MS ?? "3000") || 3000;
const ASYNC_LOG = process.env.FH_ASYNC_LOG || "";
const MAX_JOB_OUTPUT_CHARS = 64 * 1024;

function alog(entry: Record<string, unknown>) {
  if (!ASYNC_LOG) return;
  try {
    appendFileSync(ASYNC_LOG, JSON.stringify({ ts_ms: Date.now(), ...entry }) + "\n");
  } catch {}
}

export interface AsyncJob {
  id: string;
  command: string;
  cwd: string;
  startMs: number;
  detachMs: number | null;
  endMs: number | null;
  status: "running" | "completed" | "failed" | "killed" | "timed_out";
  exitCode: number | null;
  errorMsg: string | null;
  output: string;
  detached: boolean;
  notified: boolean;
  controller: AbortController;
  donePromise: Promise<void>;
}

function tailLines(text: string, maxLines = 25, maxChars = 1600): string {
  if (!text) return "(no output yet)";
  const lines = text.split(/\r?\n/);
  const sliced = lines.slice(-maxLines).join("\n");
  return sliced.length > maxChars ? sliced.slice(-maxChars) : sliced;
}

export function registerNonBlockingBash(
  pi: any,
  localCwd: string,
  bashOps: BashOperations,
  options?: { thresholdMs?: number; onMutatingBash?: (cmd: string) => void; registerBash?: boolean },
) {
  const thresholdMs = options?.thresholdMs ?? DEFAULT_THRESHOLD_MS;
  const jobs = new Map<string, AsyncJob>();
  let nextJobId = 1;
  let shuttingDown = false;
  let settledWaiterCount = 0;

  const baseBash = createBashTool(localCwd, { operations: bashOps });

  const formatFinishedSummary = (job: AsyncJob) => {
    const wall = ((job.endMs ?? performance.now()) - job.startMs) / 1000;
    return [
      `[Async job ${job.id} ${job.status}] exit_code=${job.exitCode ?? "null"} wall=${wall.toFixed(2)}s cmd=${JSON.stringify(job.command.slice(0, 120))}`,
      tailLines(job.output, 30, 1800),
    ].join("\n");
  };

  const launchJob = (command: string, cwd: string, timeout?: number): AsyncJob => {
    const id = `job_${nextJobId++}`;
    const controller = new AbortController();
    const startMs = performance.now();

    const job: AsyncJob = {
      id,
      command,
      cwd,
      startMs,
      detachMs: null,
      endMs: null,
      status: "running",
      exitCode: null,
      errorMsg: null,
      output: "",
      detached: false,
      notified: false,
      controller,
      donePromise: Promise.resolve(),
    };

    job.donePromise = (async () => {
      try {
        const res = await bashOps.exec(command, cwd, {
          onData: (chunk: Buffer) => {
            const s = chunk.toString("utf8");
            job.output += s;
            if (job.output.length > MAX_JOB_OUTPUT_CHARS) {
              job.output = job.output.slice(-MAX_JOB_OUTPUT_CHARS);
            }
          },
          signal: controller.signal,
          timeout,
        });
        job.endMs = performance.now();
        job.exitCode = res.exitCode ?? 0;
        job.status = job.exitCode === 0 ? "completed" : "failed";
      } catch (err: any) {
        job.endMs = performance.now();
        const msg = String(err?.message ?? err);
        job.errorMsg = msg;
        if (msg === "aborted") job.status = "killed";
        else if (msg.startsWith("timeout:")) job.status = "timed_out";
        else job.status = "failed";
      } finally {
        options?.onMutatingBash?.(command);
        alog({
          event: "finished",
          job_id: job.id,
          detached: job.detached,
          status: job.status,
          exit_code: job.exitCode,
          wall_ms: +((job.endMs ?? performance.now()) - job.startMs).toFixed(3),
          detach_to_end_ms: job.detachMs !== null && job.endMs !== null ? +(job.endMs - job.detachMs).toFixed(3) : 0,
        });
        if (job.detached && !job.notified && !shuttingDown) {
          job.notified = true;
          try {
            pi.sendMessage(
              {
                customType: "async_job_done",
                content: formatFinishedSummary(job),
                display: true,
                details: { job_id: job.id, status: job.status, exit_code: job.exitCode },
              },
              { triggerTurn: true, deliverAs: "steer" },
            );
          } catch {}
        }
      }
    })();

    jobs.set(id, job);
    return job;
  };

  if (options?.registerBash !== false) {
    pi.registerTool({
      ...baseBash,
      description:
        `${baseBash.description} Commands still running after ${Math.round(thresholdMs / 1000)}s automatically detach and return a background job handle so you can keep working.`,
      async execute(_toolCallId: string, params: { command: string; timeout?: number }, signal: AbortSignal | undefined, onUpdate: any, ctx: any) {
        const cwd = ctx?.cwd || localCwd;
        const job = launchJob(params.command, cwd, params.timeout);

        const onExternalAbort = () => {
          if (!job.detached) job.controller.abort();
        };
        if (signal?.aborted) {
          job.controller.abort();
          throw new Error("aborted");
        }
        signal?.addEventListener("abort", onExternalAbort, { once: true });

        let timer: ReturnType<typeof setTimeout> | undefined;
        let detachedNow = false;
        try {
          await Promise.race([
            job.donePromise,
            new Promise<void>((resolve) => {
              timer = setTimeout(() => {
                detachedNow = true;
                resolve();
              }, thresholdMs);
            }),
          ]);
        } finally {
          if (timer) clearTimeout(timer);
          signal?.removeEventListener("abort", onExternalAbort);
        }

        if (detachedNow && job.status === "running") {
          job.detached = true;
          job.detachMs = performance.now();
          alog({
            event: "detached",
            job_id: job.id,
            command: params.command.slice(0, 200),
            threshold_ms: thresholdMs,
          });
          const msg =
            `[DETACHED] Command is still running after ${(thresholdMs / 1000).toFixed(1)}s as ${job.id}.\n` +
            `You do NOT need to block: inspect files, edit code, or start other work now. ` +
            `You will receive an automatic completion message when ${job.id} finishes, or you can call bash_status/bash_wait/bash_kill.\n` +
            `Output so far:\n${tailLines(job.output, 15, 1000)}`;
          return {
            content: [{ type: "text", text: msg }],
            details: { job_id: job.id, detached: true, status: "running" },
            structuredContent: {
              output: msg,
              truncated: false,
              exit_code: -1,
              wall_time_seconds: Math.round((performance.now() - job.startMs) / 100) / 10,
            },
          };
        }

        await job.donePromise;
        const wallSec = Math.round(((job.endMs ?? performance.now()) - job.startMs) / 100) / 10;
        if (job.status === "killed") throw new Error("Command aborted");
        if (job.status === "timed_out") throw new Error(job.errorMsg || `Command timed out after ${params.timeout} seconds`);
        if (job.exitCode === null) throw new Error(job.errorMsg || "Command terminated without an exit code");
        const textOut = job.output || "(no output)";
        const sc = {
          output: textOut,
          truncated: false,
          exit_code: job.exitCode,
          wall_time_seconds: wallSec,
        };
        if (job.exitCode !== 0) {
          return {
            content: [{ type: "text", text: `${textOut}\n\nCommand exited with code ${job.exitCode}` }],
            isError: true,
            structuredContent: sc,
          };
        }
        return { content: [{ type: "text", text: textOut }], structuredContent: sc };
      },
    });
  }

  pi.registerTool({
    name: "bash_start",
    label: "bash_start",
    description: "Start a long-running shell command in the background immediately and return a job_id handle without waiting.",
    promptSnippet: "Start a background bash job and return handle immediately",
    promptGuidelines: ["Use bash_start for builds, test suites, or installs so you can do other work while they run."],
    parameters: Type.Object({
      command: Type.String({ description: "Shell command to run in the background" }),
      timeout: Type.Optional(Type.Number({ description: "Optional timeout in seconds" })),
    }),
    async execute(_id: string, params: { command: string; timeout?: number }, _sig: any, _upd: any, ctx: any) {
      const job = launchJob(params.command, ctx?.cwd || localCwd, params.timeout);
      job.detached = true;
      job.detachMs = performance.now();
      alog({ event: "started_async", job_id: job.id, command: params.command.slice(0, 200) });
      return {
        content: [{ type: "text", text: `Started ${job.id} in background: ${params.command.slice(0, 120)}` }],
        details: { job_id: job.id, status: job.status },
      };
    },
  });

  pi.registerTool({
    name: "bash_status",
    label: "bash_status",
    description: "Check status and recent output of a background bash job without blocking.",
    promptSnippet: "Check status and tail output of a background job",
    parameters: Type.Object({
      job_id: Type.String({ description: "Job ID (e.g. job_1)" }),
    }),
    async execute(_id: string, params: { job_id: string }) {
      const job = jobs.get(params.job_id);
      if (!job) {
        return { content: [{ type: "text", text: `Unknown job_id: ${params.job_id}` }], isError: true };
      }
      const elapsed = (((job.endMs ?? performance.now()) - job.startMs) / 1000).toFixed(2);
      const txt = `[${job.id} status=${job.status} exit_code=${job.exitCode ?? "null"} elapsed=${elapsed}s]\n${tailLines(job.output, 30, 1800)}`;
      return { content: [{ type: "text", text: txt }], details: { job_id: job.id, status: job.status, exit_code: job.exitCode } };
    },
  });

  pi.registerTool({
    name: "bash_wait",
    label: "bash_wait",
    description: "Wait up to timeout_sec for a background bash job to finish and return its output.",
    promptSnippet: "Wait for a background job to complete",
    parameters: Type.Object({
      job_id: Type.String({ description: "Job ID (e.g. job_1)" }),
      timeout_sec: Type.Optional(Type.Number({ description: "Max seconds to wait (default 60)" })),
    }),
    async execute(_id: string, params: { job_id: string; timeout_sec?: number }) {
      const job = jobs.get(params.job_id);
      if (!job) {
        return { content: [{ type: "text", text: `Unknown job_id: ${params.job_id}` }], isError: true };
      }
      const waitMs = Math.max(100, (params.timeout_sec ?? 60) * 1000);
      await Promise.race([job.donePromise, new Promise((r) => setTimeout(r, waitMs))]);
      if (job.status !== "running") job.notified = true;
      const txt = formatFinishedSummary(job);
      return {
        content: [{ type: "text", text: txt }],
        isError: job.status === "failed" || job.status === "timed_out",
        details: { job_id: job.id, status: job.status, exit_code: job.exitCode },
      };
    },
  });

  pi.registerTool({
    name: "bash_kill",
    label: "bash_kill",
    description: "Terminate a running background bash job.",
    promptSnippet: "Kill a running background bash job",
    parameters: Type.Object({
      job_id: Type.String({ description: "Job ID (e.g. job_1)" }),
    }),
    async execute(_id: string, params: { job_id: string }) {
      const job = jobs.get(params.job_id);
      if (!job) {
        return { content: [{ type: "text", text: `Unknown job_id: ${params.job_id}` }], isError: true };
      }
      if (job.status === "running") {
        job.notified = true;
        job.controller.abort();
        await Promise.race([job.donePromise, new Promise((r) => setTimeout(r, 1000))]);
      }
      return { content: [{ type: "text", text: `Job ${job.id} status=${job.status}` }], details: { job_id: job.id, status: job.status } };
    },
  });

  pi.on("agent_before_settle", async (event: any) => {
    const running = [...jobs.values()].filter((j) => j.status === "running");
    if (running.length === 0 || shuttingDown) return;
    if (settledWaiterCount >= 8) return; // safety guard against infinite loops
    settledWaiterCount++;
    const finished = await Promise.race([
      Promise.race(running.map((j) => j.donePromise.then(() => j))),
      new Promise<null>((r) => setTimeout(() => r(null), 120_000)),
    ]);
    if (!finished) return;
    finished.notified = true;
    alog({ event: "settle_resumed", job_id: finished.id, status: finished.status });
    return {
      entries: [
        ...event.entries,
        {
          type: "custom_message",
          customType: "async_job_done",
          content: formatFinishedSummary(finished),
          display: false,
        },
      ],
      continue: true,
    };
  });

  pi.on("before_agent_start", async (event: any) => {
    const tip = [
      "<async_tools>",
      `Long bash commands auto-detach after ${Math.round(thresholdMs / 1000)}s into a background job handle, and you also have bash_start/bash_status/bash_wait/bash_kill.`,
      "While a build, install, or test job runs in the background, keep making progress on independent reads or edits; completion notifications arrive automatically.",
      "</async_tools>",
    ].join("\n");
    return { systemPrompt: `${event.systemPrompt}\n\n${tip}` };
  });

  pi.on("session_shutdown", async () => {
    shuttingDown = true;
    for (const j of jobs.values()) {
      if (j.status === "running") {
        j.notified = true;
        j.controller.abort();
      }
    }
  });
}
