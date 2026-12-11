// Where a tooltip goes: under its trigger (above when there is no room), kept inside the viewport. It does not touch the DOM.
export type Box = { left: number; top: number; bottom: number };

export function placeTip(anchor: Box, tip: { w: number; h: number }, vw: number, vh: number, gap = 6, pad = 8) {
  const left = Math.max(pad, Math.min(anchor.left, vw - tip.w - pad));
  const below = anchor.bottom + gap;
  const top = below + tip.h + pad <= vh ? below : Math.max(pad, anchor.top - gap - tip.h);
  return { left, top };
}
