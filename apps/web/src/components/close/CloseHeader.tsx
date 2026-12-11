// The close document's title line: entity, period, status, data label, who prepared it and, in the engineering view, the
// "How this was prepared" button. On a narrow screen it also carries the counts. Display only: the page computes the values.
import type { Ref } from "react";
import Chip from "@/components/Chip";
import { ControlHint, TermHint } from "@/components/Hint";
import Icon from "@/components/Icon";
import type { Tone } from "@/lib/close";
import type { Tile } from "@/lib/closeGate";
import { personName } from "@/lib/closeGate";
import type { HintKey } from "@/lib/hints";
import type { BooksSource } from "@/lib/schemas";
import { BUTTON, EYEBROW, FOCUS } from "./styles";

const STATUS: Record<Tone, HintKey> = { red: "status.red", amber: "status.amber", green: "status.green", blue: "status.blue", neutral: "status.neutral" };
const TILE_TEXT: Record<Tone, string> = { red: "text-bad", amber: "text-warn", blue: "text-info", green: "text-good", neutral: "text-fg-muted" };

type Props = {
  entityName: string;
  period: string;
  pill: { label: string; tone: Tone };
  preparedBy?: string;
  decidedBy?: string | null;
  books?: BooksSource;
  tiles: Tile[];
  onJump: (key: Tile["key"]) => void;
  /** Present only in the engineering view: opens the drawer. */
  onHow?: (el: HTMLButtonElement) => void;
  howRef?: Ref<HTMLButtonElement>;
};

export default function CloseHeader({ entityName, period, pill, preparedBy, decidedBy, books, tiles, onJump, onHow, howRef }: Props) {
  return (
    <header className="space-y-3">
      <div className="flex flex-wrap items-start gap-x-4 gap-y-2">
        <div className="min-w-0 flex-1 space-y-1">
          <p className={EYEBROW}>Month-end close · {entityName}</p>
          <h1 className="text-[26px] font-semibold leading-tight tracking-tight">{period}</h1>
        </div>
        {onHow && (
          <ControlHint k="close.howPrepared"><button ref={howRef} onClick={(e) => onHow(e.currentTarget)} className={`${BUTTON.secondary} py-1.5 text-xs`}>
            <Icon name="code" className="h-4 w-4" />
            How this was prepared
          </button></ControlHint>
        )}
      </div>
      <div className="flex flex-wrap items-center gap-x-3 gap-y-2 text-sm">
        <Chip tone={pill.tone} hint={STATUS[pill.tone]} className="text-[13px]">{pill.label}</Chip>
        {books && (
          <TermHint k={books.kind === "generated" ? "books.synthetic" : "books.sample"}>
            <span className="inline-flex items-center gap-1 text-xs text-fg-muted"><Icon name="info" className="h-3.5 w-3.5" />{books.kind === "generated" ? "Generated books" : "Sample books"}</span>
          </TermHint>
        )}
        {preparedBy && (
          <TermHint k="summary.preparedBy" className="inline-flex items-center gap-1.5 text-fg-muted">
            <span aria-hidden className="flex h-5 w-5 items-center justify-center rounded-full bg-surface-muted text-[10px] font-semibold uppercase text-fg ring-1 ring-rule">{preparedBy.charAt(0)}</span>
            Prepared by {personName(preparedBy)}
          </TermHint>
        )}
        {decidedBy && <span className="text-fg-muted">Decided by {personName(decidedBy)}</span>}
      </div>
      {/* narrow screens: the side panel's tiles become this line */}
      <ul className="flex flex-wrap gap-x-4 gap-y-1 text-sm @4xl:hidden">
        {tiles.map((t) => (
          <li key={t.key}>
            {t.n ? (
              <ControlHint k="summary.jump"><button onClick={() => onJump(t.key)} className={`rounded underline decoration-dotted underline-offset-2 ${TILE_TEXT[t.tone]} ${t.tone === "neutral" ? "" : "font-semibold"} ${FOCUS}`}>{t.text}</button></ControlHint>
            ) : (
              <span className="text-fg-muted">{t.text}</span>
            )}
          </li>
        ))}
      </ul>
    </header>
  );
}
