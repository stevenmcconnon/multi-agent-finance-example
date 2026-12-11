// Sequencing for overlapping loads: only the most recently started one may apply its result.
/** `next()` starts a load and returns a guard that stays true only until another load starts. */
export function latestOnly() {
  let generation = 0;
  return { next: () => { const mine = ++generation; return () => mine === generation; } };
}
