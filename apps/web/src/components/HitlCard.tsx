// A write action waiting for a person: what it would do, why, its inputs, and Approve / Deny. Nothing runs until decided.
import { ControlHint } from "./Hint";
import Icon from "./Icon";

type Props = {
  tool: string;
  arguments: Record<string, unknown>;
  reason: string;
  decided?: boolean;
  busy: boolean;
  onDecide: (approved: boolean) => void;
};

const words = (id: string) => id.replaceAll("_", " ").replace(/^./, (c) => c.toUpperCase());

export default function HitlCard({ tool, arguments: args, reason, decided, busy, onDecide }: Props) {
  return (
    <div className="overflow-hidden rounded-card border border-warn/40 bg-surface shadow-card">
      <div className="flex items-center gap-2 border-b border-warn/30 bg-warn-soft px-4 py-2 text-sm font-semibold text-warn">
        <Icon name="shield" />
        {decided === undefined ? "Your approval is needed" : decided ? "Approved" : "Denied"}
      </div>
      <div className="space-y-3 p-4">
        <div>
          <p className="break-words font-semibold">{words(tool)}</p>
          {reason && <p className="mt-0.5 break-words text-sm text-fg-muted">{reason}</p>}
        </div>
        {Object.keys(args).length > 0 && (
          <dl className="divide-y divide-rule rounded-lg border border-rule text-sm">
            {Object.entries(args).map(([k, v]) => (
              <div key={k} className="grid gap-x-3 px-3 py-1.5 sm:grid-cols-[9rem_1fr]">
                <dt className="text-fg-muted">{words(k)}</dt>
                <dd className="break-words [overflow-wrap:anywhere]">{typeof v === "string" ? v : JSON.stringify(v)}</dd>
              </div>
            ))}
          </dl>
        )}
        {decided === undefined ? (
          <div className="flex flex-wrap gap-2">
            <ControlHint k={busy ? "common.busy" : "hitl.approve"} disabled={busy}><button disabled={busy} onClick={() => onDecide(true)} className="rounded-lg bg-accent px-4 py-2 text-sm font-medium text-on-accent hover:opacity-90 disabled:cursor-not-allowed disabled:bg-surface-muted disabled:text-fg-muted disabled:ring-1 disabled:ring-inset disabled:ring-rule">
              Approve
            </button></ControlHint>
            <ControlHint k={busy ? "common.busy" : "hitl.deny"} disabled={busy}><button disabled={busy} onClick={() => onDecide(false)} className="rounded-lg border border-rule bg-surface px-4 py-2 text-sm font-medium hover:bg-surface-muted disabled:cursor-not-allowed disabled:bg-surface-muted disabled:text-fg-muted disabled:ring-1 disabled:ring-inset disabled:ring-rule">
              Deny
            </button></ControlHint>
          </div>
        ) : (
          <p className="text-sm text-fg-muted">{decided ? "Approved" : "Denied"} — the agents continued from here.</p>
        )}
      </div>
    </div>
  );
}
