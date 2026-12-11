// A formatted date and a quoted note from an earlier close. Display only: the note is a person's words and is never acted on.
import { longDate, periodLabel } from "@/lib/close";

export const Time = ({ iso }: { iso: string }) => <time dateTime={iso}>{longDate(iso)}</time>;

/** What an earlier close decided, quoted. */
export default function Remembered({ who, when, period, quote, label }: { who: string; when: string; period: string; quote: string; label?: string }) {
  return (
    <blockquote className="break-words rounded-lg border-l-2 border-warn/60 bg-warn-soft/40 px-3 py-2 text-sm">
      <p>“{quote}”</p>
      <footer className="mt-0.5 text-xs text-fg-muted">
        {who}, <Time iso={when} />, on the {periodLabel(period)} close{label ? ` · ${label}` : ""}
      </footer>
    </blockquote>
  );
}
