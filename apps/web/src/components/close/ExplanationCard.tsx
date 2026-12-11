// One variance explanation as prose (paragraphs, bullet lists, numbered source chips), or a "needs a person" state when
// verification withheld it. Display only: lib/closeProse.ts splits the text and, in the product view, drops the quoted
// earlier-close sentence that the Remembered summary line stands for.
import { Fragment } from "react";
import Chip from "@/components/Chip";
import { ControlHint } from "@/components/Hint";
import Icon from "@/components/Icon";
import { explanationNotes } from "@/lib/close";
import { proseBlocks, withoutRemembered, type Inline } from "@/lib/closeProse";
import { accountLabel, commentarySource, type Source } from "@/lib/closeSources";
import { useEngineering } from "@/lib/engineering";
import type { Commentary } from "@/lib/schemas";
import LookChip from "./LookChip";
import Remembered from "./Remembered";
import { BUTTON, CARD, FOCUS } from "./styles";

export default function ExplanationCard({ commentary: c, accounts, onShow }: { commentary: Commentary; accounts: Record<string, string>; onShow: (s: Source, el: HTMLElement) => void }) {
  const label = accountLabel(c.account, accounts);
  const engineering = useEngineering();
  const text = engineering ? c.text : withoutRemembered(c.text);
  const inline = (parts: Inline[]) =>
    parts.map((p, i) =>
      typeof p === "string" ? (
        <Fragment key={i}>{p}</Fragment>
      ) : (
        <ControlHint key={i} k="explanation.marker"><button aria-label={`Open source ${p}`} onClick={(e) => onShow(commentarySource(c, accounts, p), e.currentTarget)} className={`mx-0.5 inline-flex h-4.5 min-w-4.5 -translate-y-px items-center justify-center rounded bg-accent-soft px-1 align-middle text-[11px] font-semibold tabular text-accent ring-1 ring-inset ring-accent/25 hover:bg-accent hover:text-on-accent ${FOCUS}`}>
          {p}
        </button></ControlHint>
      ),
    );
  return (
    <li className={`${CARD} space-y-3`}>
      <div className="flex flex-wrap items-center gap-2">
        <h3 className="font-semibold">{label}</h3>
        <LookChip title={label} attention={c.attention} onShow={onShow} />
      </div>
      {c.grounded ? (
        <div className="max-w-[68ch] space-y-2.5 leading-relaxed">
          {proseBlocks(text).map((b, i) =>
            b.kind === "p" ? (
              <p key={i} className="break-words">{inline(b.parts)}</p>
            ) : (
              <ul key={i} className="ml-5 list-disc space-y-1 break-words marker:text-fg-muted">
                {b.items.map((item, j) => <li key={j}>{inline(item)}</li>)}
              </ul>
            ),
          )}
        </div>
      ) : (
        <div className="flex gap-3 rounded-lg border border-warn/40 bg-warn-soft/60 p-3">
          <Icon name="person" className="mt-0.5 h-4 w-4 text-warn" />
          <p className="break-words">
            <span className="font-semibold">Needs a person to explain.</span>{" "}
            <Chip tone="red" hint="explanation.withheld">Withheld</Chip> The written explanation did not pass the check against the books, so it is not shown.
          </p>
        </div>
      )}
      {explanationNotes(c).map((n) => <Remembered key={`${n.period}-${n.quote}`} verb="accepted" {...n} />)}
      {c.citations.length > 0 && (
        <ControlHint k="explanation.sources"><button onClick={(e) => onShow(commentarySource(c, accounts), e.currentTarget)} className={BUTTON.quiet}>
          <Icon name="docs" className="h-3.5 w-3.5" />
          All sources ({c.citations.length})
        </button></ControlHint>
      )}
    </li>
  );
}
