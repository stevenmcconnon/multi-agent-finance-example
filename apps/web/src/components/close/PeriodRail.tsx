// The left rail: the entity and its months with each month's close state, plus "Generate another month…". On a narrow
// container it is two pickers at the top instead. It starts nothing itself: choosing a month calls the page's onPick.
import Chip from "@/components/Chip";
import { ControlHint, TermHint, TERM } from "@/components/Hint";
import Icon from "@/components/Icon";
import type { Tone } from "@/lib/close";
import { periodBadge, personName } from "@/lib/closeGate";
import { labelFor } from "@/lib/periods";
import type { PeriodMenu } from "@/lib/schemas";
import { EYEBROW, FIELD, FOCUS } from "./styles";

const GENERATE = "__generate";
type Props = {
  menu: PeriodMenu | null | undefined;
  entity: string;
  /** The month on screen, or "generate" while choosing a month to generate. */
  selected: string;
  /** The status of the close on screen, so the selected month says exactly what the header pill says. */
  current?: { label: string; tone: Tone } | null;
  busy: boolean;
  onEntity: (e: string) => void;
  onPick: (period: string) => void;
  onGenerate: () => void;
};

export default function PeriodRail({ menu, entity, selected, current, busy, onEntity, onPick, onGenerate }: Props) {
  const badge = (p: { period: string; state?: string | null }) => (p.period === selected && current) || periodBadge(p.state);
  if (menu === null) return null; // an older API: the start form takes typed text instead
  const ent = menu?.entities.find((e) => e.entity === entity);
  const listed = ent?.periods ?? [];
  // a month on screen that the list does not carry (generated before the list knew it) still shows, so the rail matches the page
  const extra = /^\d{4}-\d{2}$/.test(selected) && menu && !listed.some((p) => p.period === selected) ? [{ period: selected, label: "", source: "generated", note: "" }] : [];
  const months: (typeof listed[number] | (typeof extra)[number])[] = [...listed, ...extra].sort((a, b) => b.period.localeCompare(a.period));
  const entityName = (e: { entity: string; name?: string }) => e.name || e.entity;
  const entityPicker = (id: string) =>
    menu && menu.entities.length > 1 ? (
      <label htmlFor={id} className="block text-sm">
        <TermHint k="close.entity" className={`${EYEBROW} ${TERM}`}>Entity</TermHint>
        <select id={id} value={entity} disabled={busy} onChange={(e) => onEntity(e.target.value)} className={FIELD}>
          {menu.entities.map((e) => <option key={e.entity} value={e.entity}>{entityName(e)}</option>)}
        </select>
      </label>
    ) : ent ? (
      <div>
        <TermHint k="close.entity" className={`${EYEBROW} ${TERM}`}>Entity</TermHint>
        <p className="mt-1 font-semibold">{entityName(ent)}</p>
      </div>
    ) : null;

  return (
    <nav aria-label="Periods" className="min-w-0 @4xl:col-span-2 @6xl:sticky @6xl:top-20 @6xl:col-span-1 @6xl:self-start">
      {/* narrow: two pickers */}
      <div className="grid gap-3 @lg:grid-cols-2 @6xl:hidden">
        {menu && menu.entities.length > 1 && entityPicker("rail-entity-narrow")}
        <label className="block text-sm">
          <TermHint k="close.period" className={`${EYEBROW} ${TERM}`}>{menu && menu.entities.length === 1 && ent ? `${entityName(ent)} · month` : "Month"}</TermHint>
          <select value={selected} disabled={busy || !menu} onChange={(e) => (e.target.value === GENERATE ? onGenerate() : onPick(e.target.value))} className={FIELD}>
            {!menu && <option>Loading the months…</option>}
            {months.map((p) => {
              const b = badge(p);
              return <option key={p.period} value={p.period}>{labelFor(p, p.period)}{b ? ` · ${b.label}` : ""}</option>;
            })}
            {menu?.generate && <option value={GENERATE}>Generate another month…</option>}
          </select>
        </label>
      </div>

      {/* wide: the list */}
      <div className="hidden space-y-4 @6xl:block">
        {entityPicker("rail-entity")}
        <div className="space-y-1.5">
          <p className={EYEBROW}>Months</p>
          {!menu && <p className="text-sm text-fg-muted">Loading the months…</p>}
          <ul className="space-y-0.5">
            {months.map((p) => {
              const b = badge(p);
              const on = p.period === selected;
              const who = [p.prepared_by && `Prepared by ${personName(p.prepared_by)}`, p.decided_by && `decided by ${personName(p.decided_by)}`].filter(Boolean).join(", ");
              return (
                <li key={p.period}>
                  <ControlHint k="close.startAnother"><button
                    aria-current={on ? "page" : undefined}
                    disabled={busy}
                    onClick={() => onPick(p.period)}
                    className={`relative w-full rounded-lg px-3 py-2 text-left text-sm transition-colors disabled:cursor-wait ${on ? "bg-surface shadow-card ring-1 ring-rule before:absolute before:inset-y-2 before:left-0 before:w-0.5 before:rounded-full before:bg-accent" : "hover:bg-surface/70"} ${FOCUS}`}
                  >
                    <span className="flex flex-wrap items-center justify-between gap-x-2 gap-y-1">
                      <span className={`font-medium ${on ? "text-fg" : ""}`}>{labelFor(p, p.period)}</span>
                      {b && <Chip tone={b.tone}>{b.label}</Chip>}
                    </span>
                    <span className="mt-0.5 line-clamp-2 block text-xs text-fg-muted">{p.source === "generated" ? "Generated books" : p.note}</span>
                    {who && <span className="mt-0.5 block text-[11px] text-fg-muted">{who}</span>}
                  </button></ControlHint>
                </li>
              );
            })}
          </ul>
          {menu?.generate && (
            <button
              aria-current={selected === GENERATE ? "page" : undefined}
              disabled={busy}
              onClick={onGenerate}
              className={`flex w-full items-center gap-2 rounded-lg border border-dashed border-rule px-3 py-2 text-left text-sm font-medium text-fg-muted hover:border-accent/50 hover:text-accent ${selected === GENERATE ? "border-accent/60 text-accent" : ""} ${FOCUS}`}
            >
              <Icon name="plus" className="h-4 w-4" />
              Generate another month…
            </button>
          )}
        </div>
      </div>
    </nav>
  );
}

export { GENERATE };
