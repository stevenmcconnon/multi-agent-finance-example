// Class strings shared by the close screen's components, on the app's design tokens (index.css). Styling only: no logic here.
export const FOCUS = "focus-visible:outline-2 focus-visible:outline-accent";
export const FIELD = "mt-1 block w-full rounded-lg border border-rule bg-surface px-2.5 py-1.5 text-sm text-fg shadow-card";
export const CARD = "min-w-0 rounded-card border border-rule bg-surface p-4 text-sm shadow-card";
/** A figure in a column: digits line up, never wrap. */
export const NUM = "tabular whitespace-nowrap text-right";
/** Small uppercase label above a group. */
export const EYEBROW = "text-xs font-semibold uppercase tracking-[0.12em] text-fg-muted";
/** A figure that opens its record (dotted underline: see Hint.tsx). */
export const FIGURE = `rounded underline decoration-dotted decoration-fg-muted/60 underline-offset-[3px] hover:decoration-accent ${FOCUS}`;

// Disabled reads as muted, not faded: a flat muted fill with readable muted text, whatever the button's own colours.
const BTN = `inline-flex items-center justify-center gap-1.5 rounded-lg px-3.5 py-2 text-sm font-semibold transition-colors disabled:cursor-not-allowed disabled:border-rule disabled:bg-surface-muted disabled:text-fg-muted disabled:shadow-none disabled:ring-1 disabled:ring-inset disabled:ring-rule ${FOCUS}`;
export const BUTTON = {
  primary: `${BTN} bg-accent text-on-accent shadow-card hover:bg-accent/90`,
  secondary: `${BTN} border border-rule bg-surface text-fg hover:bg-surface-muted`,
  approve: `${BTN} bg-good text-on-accent hover:bg-good/90`,
  reject: `${BTN} border border-bad/40 bg-surface text-bad hover:bg-bad-soft`,
  quiet: `inline-flex items-center gap-1 rounded-md px-1.5 py-1 text-xs font-medium text-fg-muted hover:bg-surface-muted hover:text-fg ${FOCUS}`,
};
