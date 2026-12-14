// Proposal 1: Cut Round Trips via forced codemode (codemode.mode = "only") + batching prompt.
// Must be loaded before timing-ext.ts.
export default function (pi: any) {
  pi.on("before_agent_start", async (event: any) => {
    const guidance = [
      "<fast_batching>",
      "You have the `codemode` tool, which runs a JavaScript script calling tools.read, tools.bash, tools.edit, and tools.write inside the task container.",
      "To minimize LLM round trips, bundle related steps into ONE codemode script per turn whenever possible:",
      "- Batch independent reads/searches/checks in parallel with Promise.all([...]).",
      "- Chain inspection -> conditional branching -> edits/commands inside a single script instead of one tool call per turn.",
      "- Filter or summarize large tool outputs in JS before returning so only concise findings reach the next turn.",
      "</fast_batching>",
    ].join("\n");
    return {
      systemPrompt: `${event.systemPrompt}\n\n${guidance}`,
    };
  });
}
