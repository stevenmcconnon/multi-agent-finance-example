// The record a figure was computed from, in a right-side drawer (a native modal <dialog>). It does not decide what to show or
// where focus returns: the page does.
import { useEffect, useRef } from "react";
import type { Source } from "@/lib/closeSources";
import CitationList from "@/components/CitationList";
import Icon from "@/components/Icon";
import { EYEBROW } from "./styles";

/** showModal() gives the browser's own focus containment, inert background and Escape; Escape fires `close`, which calls onClose. */
export default function SourcePanel({ source, onClose }: { source: Source; onClose: () => void }) {
  const dialog = useRef<HTMLDialogElement>(null);
  const closeButton = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    dialog.current?.showModal();
    closeButton.current?.focus();
  }, []);
  return (
    <dialog
      ref={dialog}
      aria-labelledby="source-title"
      onClose={onClose}
      onClick={(e) => e.target === dialog.current && onClose()} // a click on the backdrop
      className="fixed inset-y-0 right-0 left-auto m-0 h-dvh max-h-none w-full max-w-none bg-surface p-0 text-fg shadow-pop backdrop:bg-ink/30 open:flex open:flex-col sm:w-[26rem]"
    >
      <header className="flex items-start gap-3 border-b border-rule px-5 py-4">
        <div className="min-w-0 flex-1">
          <p className={EYEBROW}>Source record</p>
          <h2 id="source-title" className="mt-1 break-words font-semibold leading-snug">{source.title}</h2>
        </div>
        <button ref={closeButton} onClick={onClose} aria-label="Close source" className="rounded-lg p-1.5 text-fg-muted hover:bg-surface-muted hover:text-fg">
          <Icon name="plus" className="h-5 w-5 rotate-45" />
        </button>
      </header>
      <div className="flex-1 space-y-4 overflow-y-auto px-5 py-4">
        {source.summary && <p className="break-words text-sm leading-relaxed">{source.summary}</p>}
        {source.rows.length > 0 && (
          <dl className="divide-y divide-rule rounded-lg border border-rule text-sm">
            {source.rows.map(([k, v], i) => (
              <div key={`${k}-${i}`} className="flex flex-wrap justify-between gap-x-4 gap-y-0.5 px-3 py-2">
                <dt className="break-words text-fg-muted">{k}</dt>
                <dd className="break-words text-right font-medium tabular">{v}</dd>
              </div>
            ))}
          </dl>
        )}
        {source.citations && (source.citations.length ? <CitationList citations={source.citations} first={source.first} /> : <p className="text-sm text-fg-muted">No source records were attached.</p>)}
        {!source.rows.length && !source.citations && <p className="text-sm text-fg-muted">No source records were attached.</p>}
      </div>
    </dialog>
  );
}
