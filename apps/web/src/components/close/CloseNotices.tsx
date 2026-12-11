// The busy line, loading skeleton, not-found notice and error alert with "Try again". Display only: the page owns the state and the retry.
import { FOCUS } from "./styles";

const NOT_FOUND = "This close was not found or belongs to another organization.";

export default function CloseNotices({ busy, status, notFound, error, onRetry }: { busy: string; status?: string; notFound: boolean; error: { message: string; retry: boolean } | null; onRetry: () => void }) {
  return (
    <>
      <p role="status" aria-live="polite" className={busy ? "text-sm text-neutral-700 dark:text-neutral-300" : "sr-only"}>
        {busy === "loading" && "Loading the close…"}
        {busy === "running" && "Reconciling bank and payables…"}
        {busy === "deciding" && "Posting your decision. Waiting for the ledger…"}
        {!busy && status}
      </p>
      {(busy === "loading" || busy === "running") && (
        <div aria-hidden className="animate-pulse space-y-3">
          <div className="h-20 rounded bg-neutral-200 dark:bg-neutral-800" />
          <div className="h-12 rounded bg-neutral-200 dark:bg-neutral-800" />
          <div className="h-12 rounded bg-neutral-200 dark:bg-neutral-800" />
          <div className="h-12 rounded bg-neutral-200 dark:bg-neutral-800" />
        </div>
      )}
      {notFound && <p role="alert" className="rounded border border-neutral-300 bg-white p-4 text-sm dark:border-neutral-700 dark:bg-neutral-900">{NOT_FOUND}</p>}
      {error && (
        <div role="alert" className="flex flex-wrap items-center gap-3 break-words rounded border border-red-300 bg-red-50 p-3 text-sm text-red-900 dark:border-red-800 dark:bg-red-950 dark:text-red-100">
          <p className="min-w-0 flex-1 basis-60">{error.message}</p>
          {error.retry && (
            <button onClick={onRetry} className={`rounded border border-red-700 px-3 py-1 font-medium ${FOCUS}`}>
              Try again
            </button>
          )}
        </div>
      )}
    </>
  );
}
