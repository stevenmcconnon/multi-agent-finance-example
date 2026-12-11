// The "Still unexplained" and "Worth a look" sections of a package under review. Display only: the model's ranking is a suggestion, not a verdict.
import { accountLabel, SUGGESTION, varianceSource, worthSource, type Source } from "@/lib/closeSources";
import { ControlHint } from "@/components/Hint";
import DrCr from "./DrCr";
import type { ClosePackage } from "@/lib/schemas";
import { Time } from "./Remembered";
import Section from "./Section";
import { CARD, FOCUS } from "./styles";

export default function ReviewExtras({ pkg, onShow }: { pkg: ClosePackage; onShow: (s: Source, el: HTMLElement) => void }) {
  const look = pkg.review.worth_a_look;
  const variances = pkg.review.remaining_variances;
  return (
    <>
      {variances.length > 0 && (
        <Section title="Still unexplained" count={variances.length} empty="">
          <ul className="space-y-1 text-sm">
            {variances.map((v) => (
              <li key={v.account} className="break-words">
                {accountLabel(v.account, pkg.accounts)}:{" "}
                <ControlHint k="figure.open"><button onClick={(e) => onShow(varianceSource(v), e.currentTarget)} className={`rounded font-mono underline decoration-dotted ${FOCUS}`}>
                  <DrCr cents={v.change_cents} />
                </button></ControlHint>{" "}
                change against last month
              </li>
            ))}
          </ul>
        </Section>
      )}
      {look && (
        <Section title="Worth a look" count={look.items.length} empty={look.note || "Nothing stood out."}>
          <p className="text-sm text-neutral-700 dark:text-neutral-300">{SUGGESTION}</p>
          <ul className="space-y-2">
            {look.items.map((i) => (
              <li key={`${i.account}-${i.date}-${i.amount_cents}`} className={CARD}>
                <p className="break-words">
                  {accountLabel(i.account, pkg.accounts)} · <Time iso={i.date} /> ·{" "}
                  <ControlHint k="figure.open"><button onClick={(e) => onShow(worthSource(i, look.scorer), e.currentTarget)} className={`rounded font-mono underline decoration-dotted ${FOCUS}`}>
                    <DrCr cents={i.amount_cents} />
                  </button></ControlHint>
                </p>
                <ul className="ml-4 list-disc break-words">{i.attention.reasons.map((r) => <li key={r}>{r}</li>)}</ul>
              </li>
            ))}
          </ul>
          {look.scorer && (
            <p className="break-words text-xs text-neutral-600 dark:text-neutral-400">
              Scored by {look.scorer.name}, fitted on {look.scorer.history_lines} lines of history: {look.scorer.history_source}.
            </p>
          )}
        </Section>
      )}
    </>
  );
}
