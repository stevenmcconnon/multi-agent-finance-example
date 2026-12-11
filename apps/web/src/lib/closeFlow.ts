// The close screen's one state machine: who is signed in, the package, busy, error. Every request is a generation-numbered transaction
// that applies its whole result at once, and only while no newer one has started. It calls no API and renders nothing.
import { latestOnly } from "./latestOnly.ts";
import type { CloseOutcome } from "./schemas/index.ts";

export type Busy = "" | "loading" | "running" | "deciding";
export type Snapshot = { me?: string; outcome: CloseOutcome | null; busy: Busy; error: { message: string; retry: boolean } | null; notFound: boolean };
type Patch = { me?: string; outcome?: CloseOutcome | null };

/** The load transaction: identity and package are fetched together and applied together. A failed identity read leaves it unknown. */
export const loadWork = (thread: string | null, getMe: () => Promise<{ user_id: string }>, getClose: (t: string) => Promise<CloseOutcome>) => async (): Promise<Patch> => {
  const [me, outcome] = await Promise.all([getMe().then((p) => p.user_id, () => undefined), thread ? getClose(thread) : null]);
  return { me, outcome };
};

export class CloseFlow {
  private snap: Snapshot = { outcome: null, busy: "", error: null, notFound: false };
  private transactions = latestOnly();
  private listeners = new Set<() => void>();
  /** `classify` turns a failure into its message, or null when it means "not found". */
  private classify: (kind: Busy, e: unknown) => string | null;
  constructor(classify: (kind: Busy, e: unknown) => string | null) {
    this.classify = classify;
  }

  get = () => this.snap;
  subscribe = (l: () => void) => (this.listeners.add(l), () => void this.listeners.delete(l));
  private set(p: Partial<Snapshot>) {
    this.snap = { ...this.snap, ...p };
    this.listeners.forEach((l) => l());
  }
  /** A message that belongs to no request (a form that failed validation). */
  setError = (error: Snapshot["error"]) => this.set({ error });

  /** Runs `work` as the newest transaction; an older one still in flight can no longer change anything. `fresh` forgets the
   * identity and package first, so a new person never sees the previous one's screen. True when this result was applied. */
  async run(kind: Busy, work: () => Promise<Patch | void>, fresh = false): Promise<boolean> {
    const current = this.transactions.next();
    this.set({ busy: kind, error: null, notFound: false, ...(fresh && { me: undefined, outcome: null }) });
    try {
      const patch = await work();
      if (!current()) return false;
      this.set({ ...patch, busy: "" });
    } catch (e) {
      if (!current()) return false;
      const message = this.classify(kind, e);
      this.set(message === null ? { notFound: true, busy: "" } : { error: { message, retry: true }, busy: "" });
    }
    return true;
  }
}
