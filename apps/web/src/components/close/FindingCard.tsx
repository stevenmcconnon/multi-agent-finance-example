// One finding (blocker, needs a person or timing item) with its level, guardrails and amount. Display only: opening a source is the page's job.
import Chip from "@/components/Chip";
import { ControlHint } from "@/components/Hint";
import type { HintKey } from "@/lib/hints";
import { findingAmount, LEVEL_LABEL, type Tone } from "@/lib/close";
import { findingSource, type Source } from "@/lib/closeSources";
import type { CloseFinding } from "@/lib/schemas";
import LookChip from "./LookChip";
import { CARD, FOCUS } from "./styles";

const LEVEL_HINT: Record<CloseFinding["level"], HintKey> = { blocker: "level.blocker", confirm: "level.confirm", info: "level.info" };
const LEVEL_TONE: Record<CloseFinding["level"], Tone> = { blocker: "red", confirm: "amber", info: "neutral" };

export default function FindingCard({ finding: f, onShow }: { finding: CloseFinding; onShow: (s: Source, el: HTMLElement) => void }) {
  const a = findingAmount(f);
  return (
    <li className={CARD}>
      <p className="flex flex-wrap items-center gap-2">
        <Chip tone={LEVEL_TONE[f.level]} hint={LEVEL_HINT[f.level]}>{LEVEL_LABEL[f.level]}</Chip>
        {f.flags.map((g) => (
          <Chip key={g} tone="blue" hint="finding.guardrail">Guardrail: {g}</Chip>
        ))}
        <LookChip title={f.kind.replaceAll("_", " ")} attention={f.attention} onShow={onShow} />
      </p>
      <p className="font-medium">
        <ControlHint k="figure.open"><button onClick={(e) => onShow(findingSource(f), e.currentTarget)} className={`rounded font-mono underline decoration-dotted ${FOCUS}`}>
          {a.amount}
        </button></ControlHint>{" "}
        {a.words}
      </p>
      <p className="break-words text-neutral-700 dark:text-neutral-300">{f.summary}</p>
    </li>
  );
}
