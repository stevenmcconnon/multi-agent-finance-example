// The engineering drawers' value cells, so they read as designed panels rather than raw logs: a long identifier cut in
// the middle with a Copy button, and a code value as words in a chip with the raw value in small monospace beside it.
import { useState } from "react";
import type { Tone } from "@/lib/close";
import { middle } from "@/lib/present";
import Chip from "./Chip";

/** A long id, middle-truncated (the whole id in its title and for screen readers), with Copy. */
export function IdValue({ id, keep = 8 }: { id: string; keep?: number }) {
  const [said, setSaid] = useState("");
  const copy = () => navigator.clipboard.writeText(id).then(() => setSaid("Copied"), () => setSaid("Copy failed"));
  return (
    <span className="inline-flex max-w-full items-center gap-2">
      <span title={id} className="min-w-0 truncate font-mono text-xs">
        <span aria-hidden>{middle(id, keep)}</span>
        <span className="sr-only">{id}</span>
      </span>
      <button type="button" onClick={() => void copy()} aria-label={`Copy ${id}`} className="shrink-0 rounded border border-rule px-1.5 py-px font-sans text-xs font-medium text-fg-muted hover:border-accent hover:text-accent">
        {said || "Copy"}
      </button>
      <span role="status" className="sr-only">{said}</span>
    </span>
  );
}

/** A code value in words, in a chip, with the raw value as a monospace caption: "Awaiting approval  awaiting_approval". */
export function CodeValue({ words, raw, tone = "neutral" }: { words: string; raw: string; tone?: Tone }) {
  return (
    <span className="inline-flex flex-wrap items-center gap-x-2 gap-y-0.5">
      <Chip tone={tone}>{words}</Chip>
      {raw !== words && <span title={raw} className="font-mono text-xs text-fg-muted">{raw}</span>}
    </span>
  );
}
