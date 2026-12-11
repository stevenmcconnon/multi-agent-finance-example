// An answer's text as headings, paragraphs and bullet lists. A real model writes light Markdown ("**Heading**", "- item",
// "**bold**"); the offline stand-in writes plain sentences. Pure: no React. Builds on lib/closeProse.ts for the blocks.
import { proseBlocks, type Inline } from "./closeProse.ts";

export type AnswerBlock = { kind: "h"; text: string } | { kind: "p"; parts: Inline[] } | { kind: "ul"; items: Inline[][] };

const HEADING = /^(?:#{1,6}\s+(.+?)|\*\*(.+?)\*\*:?)$/;

/** A paragraph that is only "**Title**" or "## Title" is a heading; everything else is kept as closeProse parsed it. */
export function answerBlocks(text: string): AnswerBlock[] {
  // a heading line stands alone even when the model leaves no blank line after it
  const spaced = text.replace(/\r\n?/g, "\n").split("\n").map((l) => (HEADING.test(l.trim()) ? `\n${l}\n` : l)).join("\n");
  return proseBlocks(spaced).map((b): AnswerBlock => {
    if (b.kind === "p" && b.parts.length === 1 && typeof b.parts[0] === "string") {
      const m = HEADING.exec(b.parts[0].trim());
      if (m) return { kind: "h", text: m[1] ?? m[2] };
    }
    return b;
  });
}

/** "a **b** c" -> [{text:"a "},{text:"b",bold:true},{text:" c"}]; an unpaired "**" is left as written. */
export function boldRuns(text: string): { text: string; bold?: true }[] {
  const runs: { text: string; bold?: true }[] = [];
  let last = 0;
  for (const m of text.matchAll(/\*\*(.+?)\*\*/g)) {
    if (m.index > last) runs.push({ text: text.slice(last, m.index) });
    runs.push({ text: m[1], bold: true });
    last = m.index + m[0].length;
  }
  if (last < text.length) runs.push({ text: text.slice(last) });
  return runs;
}
