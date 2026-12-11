// The record a figure was computed from, in a native modal <dialog>. It does not decide what to show or where focus returns: the page does.
import { useEffect, useRef } from "react";
import type { Source } from "@/lib/closeSources";
import CitationList from "@/components/CitationList";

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
      className="fixed inset-y-0 right-0 left-auto z-10 m-0 h-dvh max-h-none w-full max-w-none open:flex flex-col gap-3 overflow-y-auto border-l border-neutral-300 bg-white p-4 text-inherit shadow-xl backdrop:bg-transparent sm:w-96 dark:border-neutral-700 dark:bg-neutral-900"
    >
      <div className="flex items-start gap-2">
        <h2 id="source-title" className="min-w-0 flex-1 break-words font-semibold">
          Source: {source.title}
        </h2>
        <button ref={closeButton} onClick={onClose} className="rounded border border-neutral-300 px-2 py-1 text-sm focus-visible:outline-2 focus-visible:outline-blue-600 dark:border-neutral-700">
          Close
        </button>
      </div>
      {source.summary && <p className="break-words text-sm">{source.summary}</p>}
      {source.rows.length > 0 && (
        <dl className="space-y-1 text-sm">
          {source.rows.map(([k, v], i) => (
            <div key={`${k}-${i}`} className="flex flex-wrap justify-between gap-x-3 border-b border-neutral-100 pb-1 dark:border-neutral-800">
              <dt className="break-words text-neutral-600 dark:text-neutral-400">{k}</dt>
              <dd className="break-words font-mono">{v}</dd>
            </div>
          ))}
        </dl>
      )}
      {source.citations && (source.citations.length ? <CitationList citations={source.citations} first={source.first} /> : <p className="text-sm text-neutral-500">No source records were attached.</p>)}
      {!source.rows.length && !source.citations && <p className="text-sm text-neutral-500">No source records were attached.</p>}
    </dialog>
  );
}
