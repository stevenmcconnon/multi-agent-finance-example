// Loads a close from the URL thread, runs a long call, and remembers it for "Try again"; the state machine is lib/closeFlow.ts.
// It knows nothing about selection, marks or rendering: the page passes `onLoad` to clear its own review state.
import { useEffect, useRef, useState, useSyncExternalStore } from "react";
import { useNavigate } from "react-router-dom";
import { ApiError, errorMessage, getClose, getMe, getToken } from "@/lib/api";
import { CloseFlow, loadWork, type Busy } from "@/lib/closeFlow";
import type { CloseOutcome } from "@/lib/schemas";

export type { Busy };

const classify = (kind: Busy, e: unknown) => (kind !== "running" && e instanceof ApiError && e.status === 404 ? null : errorMessage(e));

export function useCloseReview(thread: string | null, onLoad: () => void) {
  const navigate = useNavigate();
  const [flow] = useState(() => new CloseFlow(classify));
  const state = useSyncExternalStore(flow.subscribe, flow.get);
  const lastWork = useRef<() => Promise<unknown>>(null);
  const onLoadRef = useRef(onLoad);
  useEffect(() => void (onLoadRef.current = onLoad)); // the load effect below must not re-run when the page's callback changes

  /** The outcome that was applied, or null when the call failed or a newer request replaced it first. */
  const run = (kind: Exclude<Busy, "">, work: () => Promise<CloseOutcome>) => {
    const again = async () => {
      const got: { o: CloseOutcome | null } = { o: null };
      const applied = await flow.run(kind, async () => ({ outcome: (got.o = await work()) }));
      return applied ? got.o : null;
    };
    lastWork.current = again;
    return again();
  };
  const retry = () => void lastWork.current?.();

  // load on arrival and again for a new persona: the new person sees the thread as themself
  useEffect(() => {
    if (!getToken()) return void navigate("/", { replace: true });
    const load = () => {
      onLoadRef.current();
      const again = () => flow.run(thread ? "loading" : "", loadWork(thread, getMe, getClose), true);
      lastWork.current = again;
      void again();
    };
    load();
    window.addEventListener("hr-persona", load);
    return () => window.removeEventListener("hr-persona", load);
  }, [navigate, thread, flow]);

  return { ...state, setError: flow.setError, run, retry };
}
