// Pure rules for choosing an entity and month: the default month, the range check and the label. No fetching and no React.
import { periodLabel } from "./close.ts";
import type { PeriodMenu } from "./schemas/index.ts";

export const DEFAULT_PERIOD = "2026-11";
const MONTH = /^\d{4}-(0[1-9]|1[0-2])$/;
type Range = NonNullable<PeriodMenu["generate"]>;

export const isMonth = (s: string) => MONTH.test(s);

/** The month to preselect: the demo's usual month if listed, else the latest listed, else nothing. */
export const pickPeriod = (periods: { period: string }[], preferred = DEFAULT_PERIOD) =>
  periods.some((p) => p.period === preferred) ? preferred : periods.map((p) => p.period).sort().at(-1) ?? "";

/** The entity to preselect: the one already chosen if still listed, else the first. */
export const pickEntity = (menu: PeriodMenu, current: string) => (menu.entities.some((e) => e.entity === current) ? current : menu.entities[0]?.entity ?? "");

/** "" when the month may be generated; otherwise a sentence saying why not. */
export function monthIssue(month: string, range: Range | null): string {
  if (!range) return "This API cannot generate months.";
  if (!isMonth(month)) return "Enter a month like 2026-11.";
  return month < range.from || month > range.to ? `Choose a month from ${periodLabel(range.from)} to ${periodLabel(range.to)}.` : "";
}

/** The label the API sent, or the month spelled out when it sent none. */
export const labelFor = (p: { period: string; label?: string } | undefined, period: string) => p?.label || periodLabel(period);
