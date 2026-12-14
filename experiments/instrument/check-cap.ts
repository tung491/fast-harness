// Used ONLY by live_check.sh (loaded before timing-ext.ts). Shrinks the live connectivity check to a
// tiny request through the real pi provider path: one short user message, no tools, <=64 output tokens.
export default function (pi: any) {
  pi.on("before_provider_request", (e: any) => {
    const p = e.payload ?? {};
    const out: any = { ...p, messages: [{ role: "user", content: "Reply with the single word OK." }],
                       max_completion_tokens: 64, reasoning_effort: "low" };
    delete out.tools; delete out.tool_choice; delete out.parallel_tool_calls; delete out.max_tokens;
    return out;
  });
}
