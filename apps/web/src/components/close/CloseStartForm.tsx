// The centre panel before a close exists: the chosen month, what preparing it does, and "Run the close"; a month picker when
// generating one, typed text when the API has no menu. It holds no state and does not validate: the page does.
import { ControlHint, TermHint, TERM } from "@/components/Hint";
import Icon from "@/components/Icon";
import { periodBadge } from "@/lib/closeGate";
import type { PeriodMenu } from "@/lib/schemas";
import { labelFor } from "@/lib/periods";
import { BUTTON, EYEBROW, FIELD } from "./styles";

type Props = {
  menu: PeriodMenu | null | undefined;
  entity: string;
  period: string;
  custom: boolean;
  busy: string;
  setEntity: (v: string) => void;
  setPeriod: (v: string) => void;
  onSubmit: (e: React.FormEvent) => void;
};

const STEPS = ["Match the books to the bank statement and payables", "Draft the journal entries and explain large changes", "An approver decides: nothing posts before that"];

export default function CloseStartForm({ menu, entity, period, custom, busy, setEntity, setPeriod, onSubmit }: Props) {
  const wait = !!busy || menu === undefined;
  const ent = menu?.entities.find((e) => e.entity === entity);
  const month = custom ? undefined : ent?.periods.find((p) => p.period === period);
  const title = custom ? "Generate a month" : labelFor(month, period);
  const existing = !!month?.thread_id; // the month already has a close: the button opens it
  const state = periodBadge(month?.state)?.label.toLowerCase() ?? "not started";
  return (
    <form onSubmit={onSubmit} aria-label="Start a close" className="space-y-5 rounded-card border border-rule bg-surface p-5 shadow-card sm:p-6">
      <div className="space-y-1">
        <p className={EYEBROW}>{ent?.name || entity || "Month-end close"} · {state}</p>
        <h1 className="text-2xl font-semibold tracking-tight">{menu === null ? "Prepare a close" : title}</h1>
        {month?.note && <p className="max-w-[60ch] text-sm text-fg-muted">{month.note}</p>}
      </div>

      {menu === undefined && <p className="text-sm text-fg-muted">Loading the entities and months…</p>}
      {menu === null && (
        <div className="grid gap-3 sm:grid-cols-2">
          <label className="block text-sm">
            <TermHint k="close.entity" className={TERM}>Entity</TermHint>
            <input value={entity} onChange={(e) => setEntity(e.target.value)} maxLength={64} className={FIELD} />
          </label>
          <label className="block text-sm">
            <TermHint k="close.period" className={TERM}>Period (year-month)</TermHint>
            <input value={period} onChange={(e) => setPeriod(e.target.value)} placeholder="2026-11" inputMode="numeric" className={FIELD} />
          </label>
        </div>
      )}
      {custom && menu?.generate && (
        <div className="max-w-sm space-y-1.5">
          <label className="block text-sm">
            <TermHint k="close.generate" className={TERM}>Month to generate</TermHint>
            <input type="month" value={period} min={menu.generate.from} max={menu.generate.to} onChange={(e) => setPeriod(e.target.value)} className={FIELD} />
          </label>
          <p className="flex gap-1.5 text-xs text-fg-muted"><Icon name="info" className="h-3.5 w-3.5" />Synthetic books, generated from a fixed seed: the same month always gives the same books.</p>
        </div>
      )}

      <ol className="grid gap-2 text-sm sm:grid-cols-3">
        {STEPS.map((s, i) => (
          <li key={s} className="flex gap-2 rounded-lg bg-surface-muted p-3">
            <span aria-hidden className="flex h-5 w-5 shrink-0 items-center justify-center rounded-full bg-surface text-xs font-semibold tabular text-fg-muted ring-1 ring-rule">{i + 1}</span>
            <span className="text-fg-muted">{s}</span>
          </li>
        ))}
      </ol>

      <ControlHint k={wait ? "common.busy" : "close.run"} disabled={wait}>
        <button disabled={wait} className={BUTTON.primary}>
          {busy === "running" ? "Preparing…" : existing ? "Open the close" : "Run the close"}
          <Icon name="arrow" className="h-4 w-4" />
        </button>
      </ControlHint>
    </form>
  );
}
