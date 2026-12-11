// The five example questions as cards (lib/examples.ts). `compact` is the smaller list shown under a conversation.
import { ControlHint } from "@/components/Hint";
import Icon from "@/components/Icon";
import { EXAMPLES } from "@/lib/examples";

export default function ExampleCards({ busy, compact, onPick }: { busy: boolean; compact?: boolean; onPick: (q: string) => void }) {
  return (
    <ul className={`grid gap-3 ${compact ? "" : "sm:grid-cols-2"}`}>
      {EXAMPLES.map((ex, i) => (
        <li key={ex.q} className={`min-w-0 ${!compact && i === EXAMPLES.length - 1 ? "sm:col-span-2" : ""}`}>
          <ControlHint k={busy ? "common.busy" : "chat.example"} disabled={busy}><button
            type="button"
            onClick={() => onPick(ex.q)}
            disabled={busy}
            className={`group flex h-full w-full items-start gap-3 rounded-card border border-rule bg-surface text-left shadow-card transition hover:border-accent disabled:opacity-50 ${compact ? "p-3" : "p-4"}`}
          >
            <span className="mt-0.5 shrink-0 rounded-full bg-accent-soft px-2 py-0.5 text-xs font-medium text-accent">{ex.tag}</span>
            <span className="min-w-0 flex-1">
              <span className="block font-medium">{ex.q}</span>
              {!compact && <span className="mt-1 block text-xs text-fg-muted">{ex.path}</span>}
            </span>
            <Icon name="arrow" className="mt-1 h-4 w-4 text-fg-muted transition-transform group-hover:translate-x-0.5 group-hover:text-accent" />
          </button></ControlHint>
        </li>
      ))}
    </ul>
  );
}
