// One finding (blocker, needs a person or timing item): amount in words, its level, guardrails and summary.
// Display only: opening a source is the page's job.
import Chip from "@/components/Chip";
import { ControlHint } from "@/components/Hint";
import Icon from "@/components/Icon";
import type { HintKey } from "@/lib/hints";
import { findingAmount, LEVEL_LABEL, type Tone } from "@/lib/close";
import { findingSource, type Source } from "@/lib/closeSources";
import type { CloseFinding } from "@/lib/schemas";
import LookChip from "./LookChip";
import { FIGURE } from "./styles";

const LEVEL_HINT: Record<CloseFinding["level"], HintKey> = { blocker: "level.blocker", confirm: "level.confirm", info: "level.info" };
const LEVEL_TONE: Record<CloseFinding["level"], Tone> = { blocker: "red", confirm: "amber", info: "neutral" };
const ICON_TONE: Record<CloseFinding["level"], string> = { blocker: "bg-bad-soft text-bad", confirm: "bg-warn-soft text-warn", info: "bg-surface-muted text-fg-muted" };

export default function FindingCard({ finding: f, onShow }: { finding: CloseFinding; onShow: (s: Source, el: HTMLElement) => void }) {
  const a = findingAmount(f);
  return (
    <li className={`flex min-w-0 gap-3 px-4 py-3 text-sm ${f.level === "info" ? "" : "bg-surface"}`}>
      <span aria-hidden className={`mt-0.5 flex h-7 w-7 shrink-0 items-center justify-center rounded-full ${ICON_TONE[f.level]}`}>
        <Icon name={f.level === "info" ? "calendar" : "alert"} className="h-4 w-4" />
      </span>
      <div className="min-w-0 flex-1 space-y-1">
        <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
          <p className="min-w-0 basis-56 grow font-medium">
            <ControlHint k="figure.open"><button onClick={(e) => onShow(findingSource(f), e.currentTarget)} className={`font-semibold tabular ${FIGURE}`}>{a.amount}</button></ControlHint>{" "}
            {a.words}
          </p>
          <Chip tone={LEVEL_TONE[f.level]} hint={LEVEL_HINT[f.level]}>{LEVEL_LABEL[f.level]}</Chip>
          {f.flags.map((g) => <Chip key={g} tone="blue" hint="finding.guardrail">Guardrail: {g}</Chip>)}
          <LookChip title={f.kind.replaceAll("_", " ")} attention={f.attention} onShow={onShow} />
        </div>
        <p className="break-words text-fg-muted">{f.summary}</p>
      </div>
    </li>
  );
}
