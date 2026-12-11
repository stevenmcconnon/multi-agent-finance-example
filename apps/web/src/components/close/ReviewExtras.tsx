// The "Unexplained variances" and "Suggested review" parts of a package under review. Display only: the model's ranking is a
// suggestion, not a verdict; how it was scored is in the engineering drawer.
import { accountLabel, SUGGESTION, varianceSource, worthSource, type Source } from "@/lib/closeSources";
import { ControlHint } from "@/components/Hint";
import Icon from "@/components/Icon";
import { useEngineering } from "@/lib/engineering";
import { totalText } from "@/lib/money";
import DrCr from "./DrCr";
import type { ClosePackage } from "@/lib/schemas";
import { Time } from "./Remembered";
import Section from "./Section";
import { FIGURE } from "./styles";

const LIST = "divide-y divide-rule overflow-hidden rounded-card border border-rule bg-surface text-sm shadow-card";

export default function ReviewExtras({ pkg, onShow }: { pkg: ClosePackage; onShow: (s: Source, el: HTMLElement) => void }) {
  const engineering = useEngineering();
  const look = pkg.review.worth_a_look;
  const variances = pkg.review.remaining_variances;
  return (
    <>
      {variances.length > 0 && (
        <Section title="Unexplained variances" count={variances.length} empty="" lead="Changes from last month large enough to need a written reason. A person writes these.">
          <ul className={LIST}>
            {variances.map((v) => (
              <li key={v.account} className="flex flex-wrap items-center gap-x-3 gap-y-1 px-4 py-3">
                <span className="min-w-0 flex-1 basis-48 font-medium">{accountLabel(v.account, pkg.accounts)}</span>
                <span className="text-fg-muted">
                  <ControlHint k="figure.open"><button onClick={(e) => onShow(varianceSource(v), e.currentTarget)} className={`font-semibold tabular text-fg ${FIGURE}`}>
                    <DrCr cents={v.change_cents} />
                  </button></ControlHint>{" "}
                  change{typeof v.change_pct === "number" ? ` (${v.change_pct > 0 ? "+" : ""}${v.change_pct.toFixed(1)}%)` : ""} against last month
                </span>
              </li>
            ))}
          </ul>
        </Section>
      )}
      {look && (
        <Section title="Suggested review" count={look.items.length} folded={totalText(look.items.map((i) => i.amount_cents))} empty={look.note || "Nothing stood out."} lead={<span className="inline-flex items-center gap-1.5"><Icon name="info" className="h-3.5 w-3.5 text-info" />{SUGGESTION}</span>}>
          <ul className={LIST}>
            {look.items.map((i) => (
              <li key={`${i.account}-${i.date}-${i.amount_cents}`} className="flex flex-wrap items-baseline gap-x-3 gap-y-1 px-4 py-3">
                <span className="min-w-0 flex-1 basis-48">
                  <span className="font-medium">{accountLabel(i.account, pkg.accounts)}</span>
                  <span className="text-fg-muted"> · <Time iso={i.date} /> · {i.attention.reasons.join("; ")}</span>
                </span>
                <ControlHint k="figure.open"><button onClick={(e) => onShow(worthSource(i, engineering ? look.scorer : null), e.currentTarget)} className={`font-semibold tabular ${FIGURE}`}>
                  <DrCr cents={i.amount_cents} />
                </button></ControlHint>
              </li>
            ))}
          </ul>
        </Section>
      )}
    </>
  );
}
