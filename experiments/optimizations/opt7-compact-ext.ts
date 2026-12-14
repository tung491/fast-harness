// Proposal 7: Keep Tool Results Compact (head/tail + error highlights + output handles + read_output).
// Must be loaded before timing-ext.ts.
import { appendFileSync, mkdirSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { Type } from "typebox";

const MAX_CHARS = Number(process.env.FH_COMPACT_MAX_CHARS ?? "2400") || 2400;
const MAX_LINES = Number(process.env.FH_COMPACT_MAX_LINES ?? "45") || 45;
const HEAD_LINES = 15;
const TAIL_LINES = 15;
const MAX_DIAG_LINES = 10;
const DIAG_RE = /(error|fail|failed|exception|traceback|assert|fatal|warning|undefined|cannot|denied)/i;
const COMPACT_LOG = process.env.FH_COMPACT_LOG || "";
const COMPACT_DIR = process.env.FH_COMPACT_DIR || "";

export interface CompactStoreEntry {
  handle: string;
  toolName: string;
  text: string;
  lines: string[];
  filePath?: string;
}

function clog(entry: Record<string, unknown>) {
  if (!COMPACT_LOG) return;
  try {
    appendFileSync(COMPACT_LOG, JSON.stringify({ ts_ms: Date.now(), ...entry }) + "\n");
  } catch {}
}

export function compactText(
  raw: string,
  handle: string,
  maxChars = MAX_CHARS,
  maxLines = MAX_LINES,
): { compacted: string; wasCompacted: boolean; rawChars: number; compactedChars: number; rawLines: number } {
  const lines = raw.split(/\r?\n/);
  if (raw.length <= maxChars && lines.length <= maxLines) {
    return { compacted: raw, wasCompacted: false, rawChars: raw.length, compactedChars: raw.length, rawLines: lines.length };
  }

  const head = lines.slice(0, HEAD_LINES);
  const tailStart = Math.max(HEAD_LINES, lines.length - TAIL_LINES);
  const tail = lines.slice(tailStart);

  const diag: string[] = [];
  const seenDiag = new Set<string>();
  for (let i = HEAD_LINES; i < tailStart; i++) {
    const ln = lines[i];
    if (DIAG_RE.test(ln)) {
      const trimmed = ln.trim();
      if (trimmed && !seenDiag.has(trimmed)) {
        seenDiag.add(trimmed);
        diag.push(`L${i + 1}: ${ln.slice(0, 220)}`);
        if (diag.length >= MAX_DIAG_LINES) break;
      }
    }
  }

  const omitted = Math.max(0, tailStart - HEAD_LINES);
  const parts: string[] = [
    `[COMPACTED handle=${handle} | ${lines.length} lines, ${raw.length} chars | omitted ${omitted} middle lines]`,
    "--- HEAD ---",
    ...head,
  ];
  if (diag.length > 0) {
    parts.push("--- DIAGNOSTIC LINES ---", ...diag);
  }
  if (tail.length > 0) {
    parts.push("--- TAIL ---", ...tail);
  }
  parts.push(
    `Use read_output({"handle":"${handle}","offset_line":1,"limit_lines":80,"grep":"optional_regex"}) to inspect omitted lines.`,
  );

  let compacted = parts.join("\n");
  // Hard cap in case single lines are huge (e.g. minified files)
  if (compacted.length > maxChars + 600) {
    const half = Math.floor(maxChars / 2);
    compacted =
      `[COMPACTED handle=${handle} | ${lines.length} lines, ${raw.length} chars]\n` +
      raw.slice(0, half) +
      `\n... [${raw.length - 2 * half} chars omitted] ...\n` +
      raw.slice(-half) +
      `\nUse read_output({"handle":"${handle}","offset_line":1,"limit_lines":80,"grep":"optional_regex"}) to inspect more.`;
  }

  return {
    compacted,
    wasCompacted: true,
    rawChars: raw.length,
    compactedChars: compacted.length,
    rawLines: lines.length,
  };
}

export function queryStoredOutput(
  entry: CompactStoreEntry,
  offsetLine = 1,
  limitLines = 80,
  grep?: string,
): string {
  const start = Math.max(1, Math.floor(offsetLine));
  const limit = Math.max(1, Math.min(400, Math.floor(limitLines)));

  if (grep) {
    let re: RegExp;
    try {
      re = new RegExp(grep, "i");
    } catch {
      re = new RegExp(grep.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"), "i");
    }
    const matched: string[] = [];
    for (let i = start - 1; i < entry.lines.length; i++) {
      if (re.test(entry.lines[i])) {
        matched.push(`L${i + 1}: ${entry.lines[i].slice(0, 300)}`);
        if (matched.length >= limit) break;
      }
    }
    return (
      `[handle=${entry.handle} grep=${JSON.stringify(grep)} from L${start}: ${matched.length} match(es) shown, total_lines=${entry.lines.length}]\n` +
      matched.join("\n")
    );
  }

  const slice = entry.lines.slice(start - 1, start - 1 + limit);
  const endLine = start - 1 + slice.length;
  const numbered = slice.map((l, idx) => `L${start + idx}: ${l}`);
  return (
    `[handle=${entry.handle} lines=${start}..${endLine} of ${entry.lines.length}]\n` +
    numbered.join("\n")
  );
}

export default function (pi: any) {
  const store = new Map<string, CompactStoreEntry>();
  let nextHandle = 1;
  if (COMPACT_DIR) {
    try {
      mkdirSync(COMPACT_DIR, { recursive: true });
    } catch {}
  }

  pi.registerTool({
    name: "read_output",
    label: "read_output",
    description:
      "Read paginated lines or grep matches from a compacted tool output handle (e.g. out_1).",
    promptSnippet: "Inspect omitted lines or grep within a compacted output handle",
    promptGuidelines: [
      "When a tool output is marked [COMPACTED handle=out_N ...], use read_output to inspect specific line ranges or grep for keywords instead of re-running the command.",
    ],
    parameters: Type.Object({
      handle: Type.String({ description: "Handle ID from compacted output, e.g. out_1" }),
      offset_line: Type.Optional(Type.Number({ description: "1-based start line (default 1)" })),
      limit_lines: Type.Optional(Type.Number({ description: "Max lines to return (default 80, max 400)" })),
      grep: Type.Optional(Type.String({ description: "Optional case-insensitive regex/substring filter" })),
    }),
    async execute(_id: string, params: { handle: string; offset_line?: number; limit_lines?: number; grep?: string }) {
      const entry = store.get(params.handle);
      if (!entry) {
        return {
          content: [{ type: "text", text: `Unknown output handle: ${params.handle}` }],
          isError: true,
          details: { handle: params.handle, found: false },
        };
      }
      const text = queryStoredOutput(entry, params.offset_line ?? 1, params.limit_lines ?? 80, params.grep);
      clog({
        event: "read_output",
        handle: params.handle,
        offset_line: params.offset_line ?? 1,
        limit_lines: params.limit_lines ?? 80,
        grep: params.grep ?? null,
        returned_chars: text.length,
      });
      return {
        content: [{ type: "text", text }],
        details: { handle: params.handle, total_lines: entry.lines.length },
      };
    },
  });

  pi.on("tool_result", async (event: any) => {
    // Only compact top-level results sent back to the LLM (do not break nested codemode calls!)
    if (event.parentToolCallId) return;
    if (!["bash", "read", "codemode", "bash_wait", "bash_status", "warm_search"].includes(event.toolName)) return;
    const content = Array.isArray(event.content) ? event.content : [];
    const textBlocks = content.filter((c: any) => c?.type === "text" && typeof c.text === "string");
    if (textBlocks.length === 0) return;

    const fullText = textBlocks.map((c: any) => c.text).join("\n");
    const handle = `out_${nextHandle}`;
    const res = compactText(fullText, handle);
    if (!res.wasCompacted) return;

    nextHandle++;
    let filePath: string | undefined;
    if (COMPACT_DIR) {
      filePath = join(COMPACT_DIR, `${handle}.txt`);
      try {
        writeFileSync(filePath, fullText, "utf8");
      } catch {}
    }
    store.set(handle, {
      handle,
      toolName: event.toolName,
      text: fullText,
      lines: fullText.split(/\r?\n/),
      filePath,
    });

    clog({
      event: "compacted",
      tool: event.toolName,
      handle,
      raw_chars: res.rawChars,
      compacted_chars: res.compactedChars,
      chars_saved: res.rawChars - res.compactedChars,
      raw_lines: res.rawLines,
    });

    const nonText = content.filter((c: any) => c?.type !== "text");
    return {
      content: [{ type: "text", text: res.compacted }, ...nonText],
    };
  });
}
