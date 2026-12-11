// A formatted date and a quoted note from an earlier close. Display only: the note is a person's words and is never acted on.
import { longDate, periodLabel } from "@/lib/close";

export const Time = ({ iso }: { iso: string }) => <time dateTime={iso}>{longDate(iso)}</time>;

/** What an earlier close decided, quoted. */
export default function Remembered({ who, when, period, quote, label }: { who: string; when: string; period: string; quote: string; label?: string }) {
  return (
    <blockquote className="break-words border-l-2 border-neutral-300 pl-2 text-sm text-neutral-700 dark:border-neutral-600 dark:text-neutral-300">
      <p>“{quote}”</p>
      <footer className="text-xs text-neutral-600 dark:text-neutral-400">
        {who}, <Time iso={when} />, on the {periodLabel(period)} close{label ? ` · ${label}` : ""}
      </footer>
    </blockquote>
  );
}
