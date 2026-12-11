// Engineering tool: every checkpoint the agents saved for one question thread, in order, each with its saved state.
// Refetched on a person switch: the new person gets the plain "belongs to someone else" sentence, not a stale replay.
import { Link, useNavigate, useParams } from "react-router-dom";
import { useEffect, useState } from "react";
import { TermHint, TERM } from "@/components/Hint";
import Icon from "@/components/Icon";
import { errorMessage, getReplay, getToken } from "@/lib/api";
import type { Checkpoint } from "@/lib/schemas";

export default function ReplayPage() {
  const { id } = useParams() as { id: string };
  const navigate = useNavigate();
  const [checkpoints, setCheckpoints] = useState<Checkpoint[] | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!getToken()) {
      navigate("/", { replace: true });
      return;
    }
    const load = () => {
      setCheckpoints(null);
      setError(null);
      getReplay(id).then(setCheckpoints, (e) => setError(errorMessage(e)));
    };
    load();
    window.addEventListener("hr-persona", load);
    return () => window.removeEventListener("hr-persona", load);
  }, [id, navigate]);

  // LangGraph writes two bookkeeping checkpoints named __start__ before the first node; they carry no step of the turn
  const steps = checkpoints?.filter((c) => c.node !== "__start__");
  return (
    <div className="mx-auto w-full max-w-4xl space-y-6 px-4 py-6 sm:px-6">
      <div>
        <Link to="/chat" className="inline-flex items-center gap-1 text-sm font-medium text-accent hover:underline">
          <Icon name="arrow" className="h-4 w-4 rotate-180" /> Back to Ask
        </Link>
        <div className="mt-2 flex flex-wrap items-baseline gap-x-3 gap-y-1">
          <h1 className="text-2xl font-semibold tracking-tight">Replay</h1>
          <span className="rounded-full bg-surface-muted px-2 py-0.5 text-xs font-medium text-fg-muted ring-1 ring-rule">Engineering tool</span>
        </div>
        <p className="mt-1 text-sm text-fg-muted">Every checkpoint the agents saved for this question thread, in order.</p>
        <p className="mt-1 font-mono text-xs break-all text-fg-muted">thread {id}</p>
      </div>

      {error && <p role="alert" className="flex gap-2 rounded-card border border-bad/30 bg-bad-soft p-3 text-sm"><Icon name="alert" className="mt-0.5 h-4 w-4 text-bad" />{error}</p>}
      {checkpoints === null && !error && (
        <div aria-busy className="space-y-3">
          {[0, 1, 2].map((i) => <span key={i} className="block h-14 animate-pulse rounded-card bg-surface" />)}
        </div>
      )}
      {steps?.length === 0 && <p className="rounded-card border border-dashed border-rule bg-surface p-6 text-center text-sm text-fg-muted">No checkpoints were saved for this thread.</p>}

      {steps && steps.length > 0 && (
        <ol className="relative space-y-3 border-l border-rule pl-6">
          {steps.map((c) => (
            <li key={c.checkpoint_id} className="relative">
              <span aria-hidden className="absolute -left-[1.85rem] top-4 h-2.5 w-2.5 rounded-full bg-accent ring-4 ring-surface-muted" />
              <details className="group rounded-card border border-rule bg-surface shadow-card">
                <summary className="flex cursor-pointer list-none flex-wrap items-baseline gap-x-3 gap-y-1 px-4 py-3">
                  <TermHint k="replay.step" className="font-mono text-xs text-fg-muted tabular">step {c.step}</TermHint>
                  <TermHint k="replay.node" className={`font-medium ${TERM}`}>{c.node}</TermHint>
                  <time className="ml-auto text-xs text-fg-muted">{new Date(c.at).toLocaleString()}</time>
                  <Icon name="chevron" className="h-4 w-4 self-center text-fg-muted transition-transform group-open:rotate-180" />
                </summary>
                <pre className="overflow-x-auto border-t border-rule bg-surface-muted px-4 py-3 text-xs">
                  {typeof c.state_summary === "string" ? c.state_summary : JSON.stringify(c.state_summary, null, 2)}
                </pre>
              </details>
            </li>
          ))}
        </ol>
      )}
    </div>
  );
}
