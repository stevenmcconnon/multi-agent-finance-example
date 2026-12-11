// A variance explanation's text as paragraphs and bullet lists, with its [n] source markers kept as numbers. Pure: no React.
// The model writes plain text with newlines, "- " list items and [n] markers; this turns that into blocks a page can render.

/** A run of text, or the number of a source marker. */
export type Inline = string | number;
export type ProseBlock = { kind: "p"; parts: Inline[] } | { kind: "ul"; items: Inline[][] };

/** "rose [1]. Then" -> ["rose", 1, ". Then"]: the space before a marker is dropped so it sits on the words it supports. */
export function inlineParts(text: string): Inline[] {
  const parts: Inline[] = [];
  let last = 0;
  for (const m of text.matchAll(/\s*\[(\d+)\]/g)) {
    if (m.index > last) parts.push(text.slice(last, m.index));
    parts.push(Number(m[1]));
    last = m.index + m[0].length;
  }
  if (last < text.length) parts.push(text.slice(last));
  return parts;
}

const BULLET = /^[-*•]\s+(.*)$/;

/** A blank line ends a paragraph; a line starting "- " (or "* ", "• ") is a list item; other lines join with a space. */
export function proseBlocks(text: string): ProseBlock[] {
  const blocks: ProseBlock[] = [];
  for (const chunk of text.replace(/\r\n?/g, "\n").split(/\n\s*\n/)) {
    let para: string[] = [];
    let items: string[] = [];
    const endPara = () => void (para.length && blocks.push({ kind: "p", parts: inlineParts(para.join(" ")) }), (para = []));
    const endList = () => void (items.length && blocks.push({ kind: "ul", items: items.map(inlineParts) }), (items = []));
    for (const line of chunk.split("\n").map((l) => l.trim()).filter(Boolean)) {
      const bullet = BULLET.exec(line);
      if (bullet) {
        endPara();
        items.push(bullet[1]);
      } else {
        endList();
        para.push(line);
      }
    }
    endPara();
    endList();
  }
  return blocks;
}

// The Analyst's evidence line quoting an earlier close (close/agents/analyst.py `_earlier_items`), with its own markers.
// The offline writer may cut it inside the quotation, so it ends at its first marker, never past a line end.
const REMEMBERED = /[ \t]*In an earlier close \([A-Z][a-z]+\) a controller accepted this explanation of [^\n]*?, figures omitted: "[^\n]*?(?:\s*\[\d+\])+/g;
/** The explanation without that quoted sentence, for the product view, where Remembered.tsx summarises it. Other markers keep their numbers. */
export const withoutRemembered = (text: string) => text.replace(REMEMBERED, "").trim();
