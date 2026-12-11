// The numbered list of sources behind an answer or a close figure: title, filing date, section, the quoted passage and
// a link to the original. `active` highlights the source whose chip was picked; `anchor` names each item for scrolling.
import { useEngineering } from "@/lib/engineering";
import { filingTitle, sectionLabel } from "@/lib/present";
import type { Citation } from "@/lib/schemas";
import { PassiveHint, TermHint } from "./Hint";
import Icon from "./Icon";

type Props = { citations: Citation[]; first?: number; active?: number | null; anchor?: string };

export default function CitationList({ citations, first = 1, active = null, anchor }: Props) {
  const engineering = useEngineering();
  if (!citations.length) return null;
  return (
    <ol className="space-y-2 text-sm">
      {citations.map((c, i) => {
        const n = first + i;
        const { name, filed } = filingTitle(c.title ?? c.document_id);
        const on = active === n;
        return (
          <li
            key={`${c.document_id}-${c.chunk_id ?? i}`}
            data-source={anchor ? `${anchor}-${n}` : undefined}
            className={`flex scroll-mt-24 gap-3 rounded-card border p-3 transition-colors ${on ? "border-accent bg-accent-soft" : "border-rule bg-surface"}`}
          >
            <PassiveHint k="citation.number" className="shrink-0">
              <span className={`flex h-5 min-w-5 items-center justify-center rounded px-1 text-xs font-semibold tabular ${on ? "bg-accent text-on-accent" : "bg-surface-muted text-fg-muted ring-1 ring-rule"}`}>{n}</span>
            </PassiveHint>
            <div className="min-w-0 flex-1 space-y-1 [overflow-wrap:anywhere]">
              <p className="font-medium leading-snug">{name}</p>
              <p className="text-xs text-fg-muted">
                {[filed && `Filed ${filed}`, sectionLabel(c.section)].filter(Boolean).join(" · ")}
                {engineering && c.version && <span className="font-mono"> · version {c.version}</span>}
              </p>
              {c.snippet && <blockquote className="border-l-2 border-rule pl-2 text-fg-muted">“{c.snippet}”</blockquote>}
              {/^https?:/.test(c.uri) ? (
                <a href={c.uri} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1 text-xs font-medium text-accent hover:underline">
                  Open filing on sec.gov
                  <Icon name="external" className="h-3.5 w-3.5" />
                </a>
              ) : (
                // a ledger or policy record of the close (ledger://, policy://) has no page to open: name it
                <TermHint k="citation.ledger" className="break-all font-mono text-xs text-fg-muted">{c.uri}</TermHint>
              )}
            </div>
          </li>
        );
      })}
    </ol>
  );
}
