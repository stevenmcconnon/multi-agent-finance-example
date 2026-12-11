// One variance explanation, with numbered source markers, or a "Withheld" notice when verification failed. Display only: it never edits the text.
import Chip from "@/components/Chip";
import { ControlHint } from "@/components/Hint";
import { explanationLines, explanationNotes } from "@/lib/close";
import { accountLabel, commentarySource, type Source } from "@/lib/closeSources";
import type { Commentary } from "@/lib/schemas";
import LookChip from "./LookChip";
import Remembered from "./Remembered";
import { CARD, FOCUS } from "./styles";

export default function ExplanationCard({ commentary: c, accounts, onShow }: { commentary: Commentary; accounts: Record<string, string>; onShow: (s: Source, el: HTMLElement) => void }) {
  const label = accountLabel(c.account, accounts);
  return (
    <li className={CARD}>
      <p className="flex flex-wrap items-center gap-2 font-medium">
        {label}
        <LookChip title={label} attention={c.attention} onShow={onShow} />
      </p>
      {c.grounded ? (
        <ul className="space-y-1">
          {explanationLines(c.text).map((l, i) => (
            <li key={i} className="break-words">
              {l.text}
              {l.markers.map((n) => (
                <ControlHint key={n} k="explanation.marker"><button aria-label={`Open source ${n}`} onClick={(e) => onShow(commentarySource(c, accounts, n), e.currentTarget)} className={`ml-1 rounded px-0.5 text-blue-800 underline dark:text-blue-300 ${FOCUS}`}>
                  [{n}]
                </button></ControlHint>
              ))}
            </li>
          ))}
        </ul>
      ) : (
        <p className="break-words">
          <Chip tone="red" hint="explanation.withheld">Withheld</Chip> The explanation did not pass verification, so it is not shown. A person writes this one.
        </p>
      )}
      {explanationNotes(c).map((n) => (
        <Remembered key={`${n.period}-${n.quote}`} {...n} />
      ))}
      <ControlHint k="explanation.sources"><button onClick={(e) => onShow(commentarySource(c, accounts), e.currentTarget)} className={`rounded text-xs underline ${FOCUS}`}>
        Sources ({c.citations.length})
      </button></ControlHint>
    </li>
  );
}
