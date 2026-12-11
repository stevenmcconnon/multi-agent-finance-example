// Loads a close from the URL thread, runs a long call with a busy flag, and remembers it for "Try again".
// It knows nothing about selection, marks or rendering: the page passes `onLoad` to clear its own review state.
import { useCallback, useEffect, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import { ApiError, errorMessage, getClose, getMe, getToken } from "@/lib/api";
import { latestOnly } from "@/lib/latestOnly";
import type { CloseOutcome } from "@/lib/schemas";

export type Busy = "" | "loading" | "running" | "deciding";
type Kind = Exclude<Busy, "">;

export function useCloseReview(thread: string | null, onLoad: () => void) {
  const navigate = useNavigate();
  const [me, setMe] = useState<string>();
  const [outcome, setOutcome] = useState<CloseOutcome | null>(null);
  const [busy, setBusy] = useState<Busy>("");
  const [error, setError] = useState<{ message: string; retry: boolean } | null>(null);
  const [notFound, setNotFound] = useState(false);
  const lastWork = useRef<{ kind: Kind; work: () => Promise<void> } | null>(null);
  const loads = useRef(latestOnly()); // a response from an older load (a persona or thread since changed) is dropped
  const onLoadRef = useRef(onLoad);
  useEffect(() => void (onLoadRef.current = onLoad)); // the load effect below must not re-run when the page's callback changes

  const run = useCallback(async (kind: Kind, work: () => Promise<void>) => {
    lastWork.current = { kind, work };
    setBusy(kind);
    setError(null);
    setNotFound(false);
    try {
      await work();
    } catch (e) {
      if (kind !== "running" && e instanceof ApiError && e.status === 404) setNotFound(true);
      else setError({ message: errorMessage(e), retry: true });
    } finally {
      setBusy("");
    }
  }, []);
  const retry = () => lastWork.current && void run(lastWork.current.kind, lastWork.current.work);

  // load on arrival and again for a new persona: the new person sees the thread as themself
  useEffect(() => {
    if (!getToken()) return void navigate("/", { replace: true });
    const load = () => {
      onLoadRef.current();
      setOutcome(null);
      setError(null);
      setNotFound(false);
      const current = loads.current.next();
      getMe().then((p) => current() && setMe(p.user_id), () => current() && setMe(undefined));
      if (thread) void run("loading", async () => { const o = await getClose(thread); if (current()) setOutcome(o); });
    };
    load();
    window.addEventListener("hr-persona", load);
    return () => window.removeEventListener("hr-persona", load);
  }, [navigate, thread, run]);

  return { me, outcome, setOutcome, busy, error, setError, notFound, run, retry };
}
