// The entity and month pickers that start a close; typed text when the API has no menu. It holds no state and does not validate: the page does.
import { ControlHint, TermHint, TERM } from "@/components/Hint";
import type { PeriodMenu } from "@/lib/schemas";
import { labelFor } from "@/lib/periods";
import { FIELD, FOCUS } from "./styles";

const GENERATE = "__generate";

type Props = {
  menu: PeriodMenu | null | undefined;
  entity: string;
  period: string;
  custom: boolean;
  busy: string;
  setEntity: (v: string) => void;
  setPeriod: (v: string) => void;
  setCustom: (v: boolean) => void;
  onSubmit: (e: React.FormEvent) => void;
};

export default function CloseStartForm({ menu, entity, period, custom, busy, setEntity, setPeriod, setCustom, onSubmit }: Props) {
  const wait = !!busy || menu === undefined;
  const periods = menu?.entities.find((e) => e.entity === entity)?.periods ?? [];
  const note = custom ? "" : periods.find((p) => p.period === period)?.note;
  const label = (text: string, k: "close.entity" | "close.period") => <TermHint k={k} className={TERM}>{text}</TermHint>;
  return (
    <form onSubmit={onSubmit} className="flex flex-wrap items-start gap-2 text-sm">
      {menu === undefined ? (
        <p className="min-w-0 flex-1 basis-full py-1.5 text-neutral-600 dark:text-neutral-400">Loading the entities and months…</p>
      ) : menu === null ? (
        <>
          <label className="min-w-0 flex-1 basis-32">
            {label("Entity", "close.entity")}
            <input value={entity} onChange={(e) => setEntity(e.target.value)} maxLength={64} className={FIELD} />
          </label>
          <label className="min-w-0 basis-40">
            {label("Period (year-month)", "close.period")}
            <input value={period} onChange={(e) => setPeriod(e.target.value)} placeholder="2026-11" inputMode="numeric" className={FIELD} />
          </label>
        </>
      ) : (
        <>
          <label className="min-w-0 flex-1 basis-32">
            {label("Entity", "close.entity")}
            <select value={entity} onChange={(e) => setEntity(e.target.value)} className={FIELD}>
              {menu.entities.map((e) => <option key={e.entity} value={e.entity}>{e.entity}</option>)}
            </select>
          </label>
          <div className="min-w-0 flex-1 basis-56">
            <label className="block">
              {label("Period", "close.period")}
              <select value={custom ? GENERATE : period} onChange={(e) => (e.target.value === GENERATE ? setCustom(true) : (setCustom(false), setPeriod(e.target.value)))} className={FIELD}>
                {periods.map((p) => <option key={p.period} value={p.period}>{labelFor(p, p.period)}</option>)}
                {menu.generate && <option value={GENERATE}>Generate another month…</option>}
              </select>
            </label>
            {note && <p className="mt-1 break-words text-xs text-neutral-600 dark:text-neutral-400">{note}</p>}
            {custom && menu.generate && (
              <div className="mt-2 space-y-1">
                <label className="block">
                  <TermHint k="close.generate" className={TERM}>Month to generate</TermHint>
                  <input type="month" value={period} min={menu.generate.from} max={menu.generate.to} onChange={(e) => setPeriod(e.target.value)} className={FIELD} />
                </label>
                <p className="break-words text-xs text-neutral-600 dark:text-neutral-400">Synthetic books, generated from a fixed seed: the same month always gives the same books.</p>
              </div>
            )}
          </div>
        </>
      )}
      <ControlHint k={wait ? "common.busy" : "close.run"} disabled={wait} className="mt-5">
        <button disabled={wait} className={`rounded bg-blue-700 px-4 py-1.5 font-medium text-white hover:bg-blue-800 disabled:opacity-50 ${FOCUS}`}>
          {busy === "running" ? "Preparing…" : "Run the close"}
        </button>
      </ControlHint>
    </form>
  );
}
