// A formatted date and what an earlier close decided. Display only: the note is a person's words and is never acted on.
// A remembered explanation is stored with its figures and dates masked; the product view summarises it in one line
// instead of quoting placeholders, and the engineering view shows the stored text and the date the decision was made.
import Icon from "@/components/Icon";
import { isMasked, longDate, periodLabel } from "@/lib/close";
import { personName } from "@/lib/closeGate";
import { useEngineering } from "@/lib/engineering";

export const Time = ({ iso }: { iso: string }) => <time dateTime={iso}>{longDate(iso)}</time>;

type Props = { who: string; when: string; period: string; quote: string; label?: string; verb: "accepted" | "rejected" };

/** What an earlier close decided: quoted, or summarised when its text is masked. */
export default function Remembered({ who, when, period, quote, label, verb }: Props) {
  const engineering = useEngineering();
  const month = periodLabel(period);
  const by = `${verb === "accepted" ? "Accepted" : "Rejected"} by ${personName(who)} when closing ${month}${label ? ` · ${label}` : ""}`;
  if (!engineering && isMasked(quote))
    return (
      <p className="flex gap-2 rounded-lg border-l-2 border-warn/60 bg-warn-soft/40 px-3 py-2 text-sm">
        <Icon name="replay" className="mt-0.5 h-4 w-4 shrink-0 text-warn" />
        <span>
          A similar {verb === "accepted" ? "explanation" : "entry"} was {verb} in an earlier close ({month}). Amounts and dates are hidden.
          <span className="mt-0.5 block text-xs text-fg-muted">{verb === "accepted" ? "Accepted" : "Rejected"} by {personName(who)}</span>
        </span>
      </p>
    );
  return (
    <blockquote className="break-words rounded-lg border-l-2 border-warn/60 bg-warn-soft/40 px-3 py-2 text-sm">
      <p>“{quote}”</p>
      <footer className="mt-0.5 text-xs text-fg-muted">
        {engineering ? <>{who}, <Time iso={when} />, on the {month} close{label ? ` · ${label}` : ""}</> : by}
      </footer>
    </blockquote>
  );
}
