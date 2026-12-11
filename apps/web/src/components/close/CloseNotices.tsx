// The busy line, the document-shaped loading skeleton, the not-found notice and the error alert with "Try again".
// Display only: the page owns the state and the retry.
import Icon from "@/components/Icon";
import { BUTTON } from "./styles";

const NOT_FOUND = "This close was not found or belongs to another organization.";
const BAR = "rounded bg-rule/70";

export default function CloseNotices({ busy, status, notFound, error, onRetry, preparing }: { busy: string; status?: string; notFound: boolean; error: { message: string; retry: boolean } | null; onRetry: () => void; preparing?: string }) {
  const loading = busy === "loading" || busy === "running";
  return (
    <>
      <p role="status" aria-live="polite" className={busy === "running" ? "sr-only" : busy ? "text-sm text-fg-muted" : "sr-only"}>
        {busy === "loading" && "Loading the close…"}
        {busy === "running" && "Reconciling bank and payables…"}
        {busy === "deciding" && "Posting your decision. Waiting for the ledger…"}
        {!busy && status}
      </p>
      {busy === "running" && (
        <div aria-hidden className="flex items-center gap-3 rounded-card border border-rule bg-surface p-4 text-sm shadow-card">
          <span className="h-5 w-5 shrink-0 animate-spin rounded-full border-2 border-accent/25 border-t-accent motion-reduce:animate-none" />
          <div>
            <p className="font-semibold">Preparing {preparing ?? "the close"}</p>
            <p className="text-fg-muted">The agents reconcile the bank and payables, draft entries, explain variances and review the books. Nothing posts until an approver decides.</p>
          </div>
        </div>
      )}
      {loading && (
        <div aria-hidden className="animate-pulse space-y-6 motion-reduce:animate-none">
          <div className="space-y-3">
            <div className={`h-3 w-40 ${BAR}`} />
            <div className={`h-7 w-72 ${BAR}`} />
            <div className={`h-3 w-56 ${BAR}`} />
          </div>
          {[0, 1, 2].map((i) => (
            <div key={i} className="space-y-2 rounded-card border border-rule bg-surface p-4">
              <div className={`h-4 w-1/2 ${BAR}`} />
              <div className={`h-3 w-5/6 ${BAR}`} />
            </div>
          ))}
        </div>
      )}
      {notFound && (
        <p role="alert" className="flex gap-3 rounded-card border border-rule bg-surface p-4 text-sm shadow-card">
          <Icon name="info" className="mt-0.5 h-4 w-4 text-fg-muted" />
          {NOT_FOUND}
        </p>
      )}
      {error && (
        <div role="alert" className="flex flex-wrap items-center gap-3 break-words rounded-card border border-bad/40 bg-bad-soft p-4 text-sm">
          <Icon name="alert" className="h-4 w-4 text-bad" />
          <p className="min-w-0 flex-1 basis-60">{error.message}</p>
          {error.retry && <button onClick={onRetry} className={BUTTON.secondary}>Try again</button>}
        </div>
      )}
    </>
  );
}
