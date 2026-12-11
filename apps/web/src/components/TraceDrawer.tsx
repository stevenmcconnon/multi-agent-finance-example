// One turn's full agent trace in a right-side drawer (engineering view): a native modal <dialog>, so the browser traps
// focus and Escape closes it. The page owns which turn is open and returns focus to the button that opened it.
import { useEffect, useRef } from "react";
import { Link } from "react-router-dom";
import EventTimeline, { type TimelineItem } from "./EventTimeline";
import { IdValue } from "./TechValue";
import { ControlHint, TermHint } from "./Hint";
import Icon from "./Icon";

type Props = { question: string; items: TimelineItem[]; threadId: string; busy: boolean; onDecide: (approved: boolean) => void; onClose: () => void };

export default function TraceDrawer({ question, items, threadId, busy, onDecide, onClose }: Props) {
  const dialog = useRef<HTMLDialogElement>(null);
  const closeButton = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    dialog.current?.showModal();
    closeButton.current?.focus();
  }, []);
  return (
    <dialog
      ref={dialog}
      aria-labelledby="trace-title"
      onClose={onClose}
      onClick={(e) => e.target === dialog.current && dialog.current.close()} // a click on the backdrop
      className="fixed inset-y-0 right-0 left-auto m-0 h-dvh max-h-none w-full max-w-none bg-surface p-0 text-fg shadow-pop backdrop:bg-ink/40 open:flex open:flex-col sm:w-[34rem]"
    >
      <header className="flex items-start gap-3 border-b border-rule px-5 py-4">
        <div className="min-w-0 flex-1">
          <p className="text-xs font-semibold tracking-[0.12em] text-fg-muted">HOW THE AGENTS GOT THERE</p>
          <h2 id="trace-title" className="mt-1 break-words font-semibold leading-snug">{question}</h2>
        </div>
        <button ref={closeButton} type="button" onClick={() => dialog.current?.close()} aria-label="Close trace" className="rounded-lg p-1.5 text-fg-muted hover:bg-surface-muted hover:text-fg">
          <Icon name="plus" className="h-5 w-5 rotate-45" />
        </button>
      </header>
      <div className="flex flex-wrap items-center gap-x-4 gap-y-1 border-b border-rule bg-surface-muted px-5 py-2 text-xs">
        <span className="flex min-w-0 items-center gap-2 text-fg-muted">
          <TermHint k="chat.thread">Thread</TermHint>
          <IdValue id={threadId} />
        </span>
        <ControlHint k="chat.replay"><Link to={`/threads/${threadId}`} className="ml-auto inline-flex items-center gap-1 font-medium text-accent hover:underline">
          <Icon name="replay" className="h-3.5 w-3.5" />
          Open replay page
        </Link></ControlHint>
      </div>
      <div className="flex-1 overflow-y-auto px-5 py-5">
        <EventTimeline items={items} busy={busy} onDecide={onDecide} />
      </div>
    </dialog>
  );
}
