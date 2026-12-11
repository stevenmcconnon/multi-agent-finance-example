import { sectionLabel } from "@/lib/present";
import type { Citation } from "@/lib/schemas";
import { PassiveHint, TermHint } from "./Hint";

export default function CitationList({ citations, first = 1 }: { citations: Citation[]; first?: number }) {
  if (!citations.length) return null;
  return (
    <ol className="space-y-1 text-sm">
      {citations.map((c, i) => (
        <li key={`${c.document_id}-${c.chunk_id ?? i}`} className="flex gap-2">
          <PassiveHint k="citation.number" className="shrink-0 text-neutral-500">[{first + i}]</PassiveHint>
          <span className="min-w-0 break-words">
            <span className="font-medium">{c.title ?? c.document_id}</span>
            {sectionLabel(c.section) && <span className="text-neutral-500"> · section: {c.section}</span>}
            {c.version && <span className="text-neutral-500"> · version {c.version}</span>}
            {" · "}
            {/^https?:/.test(c.uri) ? (
              <a href={c.uri} target="_blank" rel="noreferrer" className="text-blue-700 underline dark:text-blue-300">
                Open filing on sec.gov
              </a>
            ) : (
              // a ledger or policy record of the close (ledger://, policy://) has no page to open: name it
              <TermHint k="citation.ledger" className="break-all font-mono text-xs">{c.uri}</TermHint>
            )}
            {c.snippet && <span className="block text-neutral-600 dark:text-neutral-400">“{c.snippet}”</span>}
          </span>
        </li>
      ))}
    </ol>
  );
}
