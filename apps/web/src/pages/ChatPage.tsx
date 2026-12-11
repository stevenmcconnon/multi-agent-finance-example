// The Ask page: a conversation about company filings. It owns the thread (follow-ups stay in it), the streamed turns,
// the approval of a write action, the "re-ask as another person" compare view, which source is highlighted, and which
// turn's trace drawer is open. `?q=` runs a question on arrival (the home page's "Ask about a filing" card).
import { useNavigate, useSearchParams } from "react-router-dom";
import { useEffect, useRef, useState } from "react";
import CitationList from "@/components/CitationList";
import { ControlHint, TermHint } from "@/components/Hint";
import Icon from "@/components/Icon";
import TraceDrawer from "@/components/TraceDrawer";
import ExampleCards from "@/components/ask/ExampleCards";
import TurnView, { type Turn } from "@/components/ask/TurnView";
import { PERSONAS, approve, errorMessage, getMe, getToken, streamChat, switchPersona } from "@/lib/api";
import { useEngineering } from "@/lib/engineering";
import { rememberThread } from "@/lib/lastThread";

type Persona = (typeof PERSONAS)[number]["user"];

export default function ChatPage() {
  const navigate = useNavigate();
  const engineering = useEngineering();
  const [params, setParams] = useSearchParams();
  const [threadId, setThreadId] = useState(() => crypto.randomUUID());
  const [turns, setTurns] = useState<Turn[]>([]);
  // shortcut: compare view keeps only the latest two runs, upgrade when more than two personas are compared at once.
  const [prior, setPrior] = useState<Turn | null>(null);
  const [question, setQuestion] = useState("");
  const [busy, setBusy] = useState(false);
  const [showExamples, setShowExamples] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [source, setSource] = useState<{ turn: string; n: number } | null>(null); // the highlighted source
  const [trace, setTrace] = useState<string | null>(null); // the turn whose trace drawer is open
  const traceOpener = useRef<HTMLButtonElement | null>(null);
  const reAsking = useRef(false); // "Re-ask as" switches persona itself and keeps the compare view
  const autoAsked = useRef(false);
  const input = useRef<HTMLInputElement>(null);
  const liveTurn = useRef<HTMLElement>(null);

  useEffect(() => {
    if (!getToken()) navigate("/", { replace: true });
  }, [navigate]);

  useEffect(() => {
    // the input is disabled during a turn, which drops focus; give it back without scrolling away from the answer
    if (!busy) input.current?.focus({ preventScroll: true });
  }, [busy]);

  // The result (or an approval that is waiting) sits right under the question; bring it into view when it lands.
  const live = turns[turns.length - 1];
  const landed = live?.items.some((it) => it.event.type === "answer")
    ? "answer"
    : live?.items.some((it) => it.event.type === "hitl" && it.hitlDecision === undefined)
      ? "approval"
      : "";
  useEffect(() => {
    if (landed) liveTurn.current?.scrollIntoView({ block: "start" });
  }, [landed, turns.length]);

  const pushEvent = (item: Turn["items"][number]) =>
    setTurns((ts) => ts.map((t, i) => (i === ts.length - 1 ? { ...t, items: [...t.items, item] } : t)));

  const run = async (work: () => Promise<void>) => {
    setBusy(true);
    setError(null);
    setNotice(null);
    try {
      await work();
    } catch (e) {
      setError(errorMessage(e));
    } finally {
      setBusy(false);
    }
  };

  // identity is read at ask time so the column header always names who the server saw
  const start = (q: string, tid: string, fresh: boolean) =>
    run(async () => {
      const me = await getMe();
      const turn: Turn = { id: crypto.randomUUID(), thread: tid, question: q, items: [], user: me.user_id, groups: me.groups };
      setTurns((ts) => (fresh ? [turn] : [...ts, turn]));
      rememberThread(tid);
      await streamChat(q, tid, (ev) => pushEvent({ event: ev }));
    });

  useEffect(() => {
    // the home page's card: run its question once, then drop it from the address so a reload does not ask again
    const q = params.get("q");
    if (!q || autoAsked.current || !getToken()) return;
    autoAsked.current = true;
    setParams({}, { replace: true });
    void start(q, threadId, true);
  });

  const ask = (e: React.FormEvent) => {
    e.preventDefault();
    const q = question.trim();
    if (!q || busy) return;
    setQuestion("");
    setShowExamples(false);
    start(q, threadId, false);
  };

  const tryExample = (q: string) => {
    if (busy) return;
    setQuestion("");
    setShowExamples(false);
    if (!prior) return start(q, threadId, turns.length === 0);
    // out of the compare view: an example is a new question, so it gets a new thread
    const tid = crypto.randomUUID();
    setPrior(null);
    setThreadId(tid);
    start(q, tid, true);
  };

  const reAsk = (t: Turn, user: Persona) =>
    run(async () => {
      reAsking.current = true;
      try {
        await switchPersona(user);
      } finally {
        reAsking.current = false;
      }
      const tid = crypto.randomUUID();
      setPrior(t);
      setThreadId(tid);
      setTurns([]);
      const me = await getMe();
      const turn: Turn = { id: crypto.randomUUID(), thread: tid, question: t.question, items: [], user: me.user_id, groups: me.groups };
      setTurns([turn]);
      rememberThread(tid);
      await streamChat(t.question, tid, (ev) => pushEvent({ event: ev }));
    });

  const decide = (approved: boolean) => {
    // mark the pending hitl card decided, then resume the stream into the same turn
    setTurns((ts) =>
      ts.map((t, i) =>
        i === ts.length - 1
          ? { ...t, items: t.items.map((it) => (it.event.type === "hitl" && it.hitlDecision === undefined ? { ...it, hitlDecision: approved } : it)) }
          : t,
      ),
    );
    run(() => approve(threadId, approved, (ev) => pushEvent({ event: ev })));
  };

  const newThread = () => {
    setThreadId(crypto.randomUUID());
    setTurns([]);
    setPrior(null);
    setError(null);
    setNotice(null);
    setShowExamples(false);
    setSource(null);
  };

  useEffect(() => {
    // A thread belongs to whoever opened it (the API answers 403 to anyone else), so a header persona switch starts a new one.
    const onPersona = (e: Event) => {
      if (reAsking.current) return;
      newThread();
      setNotice(`Switched to ${(e as CustomEvent<string>).detail}. Started a new conversation, because a conversation belongs to the person who opened it.`);
    };
    window.addEventListener("hr-persona", onPersona);
    return () => window.removeEventListener("hr-persona", onPersona);
  }, []);

  const pickSource = (turn: string, n: number, scroll: boolean) => {
    setSource({ turn, n });
    if (!scroll) return;
    // the same source is listed under the answer (narrow screens) and in the rail (wide): scroll the one on screen
    const shown = [...document.querySelectorAll<HTMLElement>(`[data-source="${turn}-${n}"]`)].find((el) => el.offsetParent !== null);
    shown?.scrollIntoView({ block: "nearest", behavior: "smooth" });
  };

  const all = prior ? [prior, ...turns] : turns;
  const citationsOf = (t?: Turn) => {
    const a = t?.items.find((it) => it.event.type === "answer")?.event;
    return a?.type === "answer" ? a.data.citations : [];
  };
  // the rail follows the highlighted source's turn, else the latest answer that cites anything
  const railTurn = all.find((t) => t.id === source?.turn) ?? [...turns].reverse().find((t) => citationsOf(t).length > 0);
  const railCitations = citationsOf(railTurn);
  const railShown = !prior;
  const traced = all.find((t) => t.id === trace);

  const view = (t: Turn, isLive: boolean, last: boolean) => (
    <section key={t.id} ref={isLive && last ? liveTurn : undefined} className="min-w-0 scroll-mt-28 md:scroll-mt-20">
      <TurnView
        turn={t}
        running={isLive && last && busy}
        waitingApproval={isLive && last}
        busy={busy}
        compare={!!prior}
        railShown={railShown}
        activeSource={source?.turn === t.id ? source.n : null}
        onSource={(n, scroll) => pickSource(t.id, n, scroll)}
        onDecide={decide}
        onTrace={(opener) => {
          traceOpener.current = opener;
          setTrace(t.id);
        }}
        onReAsk={(user) => reAsk(t, user)}
      />
    </section>
  );

  const empty = turns.length === 0 && !prior;
  return (
    <div className={`mx-auto flex w-full flex-1 flex-col px-4 pt-6 sm:px-6 ${prior ? "max-w-7xl" : "max-w-6xl"}`}>
      <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
        <div className="min-w-0">
          <h1 className="text-2xl font-semibold tracking-tight">Ask</h1>
          <p className="text-sm text-fg-muted">Questions about company filings, answered from documents you may read, with sources.</p>
        </div>
        <div className="ml-auto flex items-center gap-3">
          {engineering && !empty && <TermHint k="chat.thread" className="hidden max-w-56 truncate font-mono text-xs text-fg-muted sm:inline-block">thread {threadId}</TermHint>}
          {!empty && (
            <ControlHint k={busy ? "common.busy" : "chat.newThread"} disabled={busy}><button onClick={newThread} disabled={busy} className="inline-flex items-center gap-1.5 rounded-lg border border-rule bg-surface px-3 py-1.5 text-sm font-medium hover:border-accent hover:text-accent disabled:cursor-not-allowed disabled:bg-surface-muted disabled:text-fg-muted disabled:ring-1 disabled:ring-inset disabled:ring-rule">
              <Icon name="plus" /> New conversation
            </button></ControlHint>
          )}
        </div>
      </div>

      <div className={`mt-6 grid flex-1 gap-8 ${railShown && !empty ? "xl:grid-cols-[minmax(0,1fr)_22rem]" : ""}`}>
        <div className="flex min-w-0 flex-col">
          <div className="flex-1 space-y-10 pb-6">
            {empty && (
              <div className="mx-auto max-w-3xl pt-4 sm:pt-10">
                <span className="flex h-11 w-11 items-center justify-center rounded-card bg-accent-soft text-accent"><Icon name="chat" className="h-6 w-6" /></span>
                <h2 className="mt-4 text-2xl font-semibold tracking-tight sm:text-3xl">Ask about any filing you can read.</h2>
                <p className="mt-2 max-w-2xl text-fg-muted">
                  Every answer comes only from documents your role may open, names its sources, and is checked against them before you see it. Actions wait for a person to approve.
                </p>
                <p className="mt-8 mb-3 text-xs font-semibold tracking-[0.12em] text-fg-muted">TRY ONE OF THESE</p>
                <ExampleCards busy={busy} onPick={tryExample} />
              </div>
            )}

            {prior ? (
              <div className="grid gap-8 lg:grid-cols-2">
                <div className="min-w-0 space-y-10">{view(prior, false, false)}</div>
                <div className="min-w-0 space-y-10">{turns.map((t, i) => view(t, true, i === turns.length - 1))}</div>
              </div>
            ) : (
              <div className="mx-auto max-w-3xl space-y-10">{turns.map((t, i) => view(t, true, i === turns.length - 1))}</div>
            )}

            {(notice || error || (showExamples && !empty)) && (
              <div className="mx-auto max-w-3xl space-y-3">
                {notice && <p role="status" className="flex gap-2 rounded-card border border-info/25 bg-info-soft p-3 text-sm"><Icon name="info" className="mt-0.5 h-4 w-4 text-info" />{notice}</p>}
                {error && <p role="alert" className="flex gap-2 rounded-card border border-bad/30 bg-bad-soft p-3 text-sm"><Icon name="alert" className="mt-0.5 h-4 w-4 text-bad" />{error}</p>}
                {showExamples && !empty && <ExampleCards busy={busy} compact onPick={tryExample} />}
              </div>
            )}
          </div>

          <form onSubmit={ask} className="sticky bottom-0 z-10 -mx-4 bg-gradient-to-t from-surface-muted from-70% to-transparent px-4 pt-4 pb-4 sm:-mx-6 sm:px-6">
            <div className="mx-auto max-w-3xl">
              <div className="flex items-center gap-2 rounded-card border border-rule bg-surface p-1.5 pl-4 shadow-card focus-within:border-accent">
                <input
                  ref={input}
                  value={question}
                  onChange={(e) => setQuestion(e.target.value)}
                  aria-label={turns.length ? "Follow-up question" : "Your question"}
                  placeholder={turns.length ? "Ask a follow-up…" : "Ask about the filings…"}
                  disabled={busy}
                  className="min-w-0 flex-1 bg-transparent py-1.5 outline-none placeholder:text-fg-muted focus-visible:outline-none"
                />
                <ControlHint k={busy ? "common.busy" : !question.trim() ? "chat.askEmpty" : "chat.ask"} disabled={busy || !question.trim()}><button type="submit" disabled={busy || !question.trim()} className="inline-flex items-center gap-1.5 rounded-lg bg-accent px-4 py-2 text-sm font-medium text-on-accent hover:opacity-90 disabled:cursor-not-allowed disabled:bg-surface-muted disabled:text-fg-muted disabled:ring-1 disabled:ring-inset disabled:ring-rule">
                  Ask <Icon name="arrow" />
                </button></ControlHint>
              </div>
              <div className="mt-1.5 flex items-center gap-3 px-1 text-xs text-fg-muted">
                <span>Answers use only documents your role may read.</span>
                {!empty && (
                  <ControlHint k="chat.examples"><button type="button" aria-expanded={showExamples} onClick={() => setShowExamples((v) => !v)} className="ml-auto font-medium text-accent hover:underline">
                    {showExamples ? "Hide examples" : "Examples"}
                  </button></ControlHint>
                )}
              </div>
            </div>
          </form>
        </div>

        {railShown && !empty && (
          <aside aria-labelledby="sources-rail" className="hidden xl:block">
            <div className="sticky top-24 max-h-[calc(100dvh-8rem)] overflow-y-auto rounded-card border border-rule bg-surface p-4 shadow-card">
              <h2 id="sources-rail" className="flex items-baseline justify-between text-sm font-semibold">
                Sources
                {railCitations.length > 0 && <span className="text-xs font-normal text-fg-muted tabular">{railCitations.length}</span>}
              </h2>
              {railTurn && railCitations.length > 0 ? (
                <>
                  <p className="mt-0.5 mb-3 line-clamp-2 text-xs text-fg-muted">Cited in the answer to “{railTurn.question}”</p>
                  <CitationList citations={railCitations} active={source?.turn === railTurn.id ? source.n : null} anchor={railTurn.id} />
                </>
              ) : (
                <p className="mt-2 text-sm text-fg-muted">{busy ? "Sources appear here when the answer arrives." : "Sources appear here when an answer cites a filing."}</p>
              )}
            </div>
          </aside>
        )}
      </div>

      {traced && (
        <TraceDrawer
          question={traced.question}
          items={traced.items}
          threadId={traced.thread}
          busy={busy && traced === live}
          onDecide={decide}
          onClose={() => {
            setTrace(null);
            traceOpener.current?.focus();
          }}
        />
      )}
    </div>
  );
}
