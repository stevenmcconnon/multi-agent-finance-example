// A trial-balance figure with its Dr/Cr suffix explained on hover. It formats nothing itself: lib/money.ts does.
import { PassiveHint, TERM } from "@/components/Hint";
import { drCr } from "@/lib/money";

export default function DrCr({ cents }: { cents: number }) {
  const m = /^(.*) (Dr|Cr)$/.exec(drCr(cents));
  if (!m) return <>{drCr(cents)}</>;
  return <>{m[1]} <PassiveHint k={m[2] === "Dr" ? "term.dr" : "term.cr"} className={TERM}>{m[2]}</PassiveHint></>;
}
