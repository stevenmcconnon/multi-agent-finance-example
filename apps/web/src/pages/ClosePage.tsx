import { useNavigate, useSearchParams } from "react-router-dom";
import { useCallback, useEffect, useRef, useState } from "react";
import BalanceTable from "@/components/BalanceTable";
import Chip from "@/components/Chip";
import DecisionBar from "@/components/DecisionBar";
import JournalTable from "@/components/JournalTable";
import SourcePanel from "@/components/SourcePanel";
import SummaryStrip from "@/components/SummaryStrip";
import { ApiError, decideClose, errorMessage, getClose, getMe, getToken, startClose } from "@/lib/api";
import {
  accountLabel, accountSource, allOpened, approveRemaining, attentionSource, buildDecision, commentarySource, decisionCounts, earlierNotes, entryHeading, entrySource,
  entryState, explanationLines, explanationNotes, findingAmount, findingSource, isDecided, isYearEndEntry, LEVEL_LABEL, longDate, nextUndecided, outcomeWords, periodLabel, readyToSubmit,
  refusalText, releaseLine, resultBanner, separationBlock, statusPill, SUGGESTION, summaryCounts, touchedAccounts, triage, varianceSource, viewOf, worthSource,
  type Marks, type Notes, type Source, type SummaryCount, type Tone,
} from "@/lib/close";
import { drCr, lineTotals, usd } from "@/lib/money";
import type { Attention, CloseEntry, CloseFinding, CloseOutcome, Commentary } from "@/lib/schemas";

const PERIOD = /^\d{4}-(0[1-9]|1[0-2])$/; // mirrors PERIOD_PATTERN in close/books.py; the server checks it again
const FOCUS = "focus-visible:outline-2 focus-visible:outline-blue-600";
const FIELD = "w-full rounded border border-neutral-300 bg-white px-2 py-1.5 dark:border-neutral-700 dark:bg-neutral-900";
const CARD = "min-w-0 space-y-1 rounded border border-neutral-200 bg-white p-3 text-sm dark:border-neutral-800 dark:bg-neutral-900";
const LEVEL_TONE: Record<CloseFinding["level"], Tone> = { blocker: "red", confirm: "amber", info: "neutral" };
const BANNER: Record<Tone, string> = {
  green: "border-green-600 bg-green-50 dark:bg-green-950/40",
  amber: "border-amber-600 bg-amber-50 dark:bg-amber-950/40",
  red: "border-red-600 bg-red-50 dark:bg-red-950/40",
  blue: "border-blue-600 bg-blue-50 dark:bg-blue-950/40",
  neutral: "border-neutral-400 bg-white dark:bg-neutral-900",
};
const SECTION_ID: Record<SummaryCount["key"], string> = { blockers: "sec-blockers", entries: "sec-entries", people: "sec-people", timing: "sec-timing" };
const NOT_FOUND = "This close was not found or belongs to another organization.";
const editable = (t: EventTarget | null) => t instanceof HTMLElement && ["INPUT", "TEXTAREA", "SELECT"].includes(t.tagName);

const Time = ({ iso }: { iso: string }) => <time dateTime={iso}>{longDate(iso)}</time>;

/** What an earlier close decided, quoted. The text is a person's note: it is shown as a quotation and never acted on. */
function Remembered({ who, when, period, quote, label }: { who: string; when: string; period: string; quote: string; label?: string }) {
  return (
    <blockquote className="break-words border-l-2 border-neutral-300 pl-2 text-sm text-neutral-700 dark:border-neutral-600 dark:text-neutral-300">
      <p>“{quote}”</p>
      <footer className="text-xs text-neutral-600 dark:text-neutral-400">
        {who}, <Time iso={when} />, on the {periodLabel(period)} close{label ? ` · ${label}` : ""}
      </footer>
    </blockquote>
  );
}

function Section({ id, title, count, empty, children }: { id?: string; title: string; count: number; empty: string; children: React.ReactNode }) {
  return (
    <section id={id} tabIndex={-1} aria-label={title} className="scroll-mt-4 space-y-2 focus:outline-none">
      <h2 className="text-sm font-bold uppercase tracking-wide text-neutral-700 dark:text-neutral-300">
        {title} ({count})
      </h2>
      {count ? children : <p className="text-sm text-neutral-600 dark:text-neutral-400">{empty}</p>}
    </section>
  );
}

function StartForm({ entity, period, busy, setEntity, setPeriod, onSubmit }: { entity: string; period: string; busy: string; setEntity: (v: string) => void; setPeriod: (v: string) => void; onSubmit: (e: React.FormEvent) => void }) {
  return (
    <form onSubmit={onSubmit} className="flex flex-wrap items-end gap-2 text-sm">
      <label className="min-w-0 flex-1 basis-32">
        Entity
        <input value={entity} onChange={(e) => setEntity(e.target.value)} maxLength={64} className={FIELD} />
      </label>
      <label className="min-w-0 basis-40">
        Period (year-month)
        <input value={period} onChange={(e) => setPeriod(e.target.value)} placeholder="2026-11" inputMode="numeric" className={FIELD} />
      </label>
      <button disabled={!!busy} className={`rounded bg-blue-700 px-4 py-1.5 font-medium text-white hover:bg-blue-800 disabled:opacity-50 ${FOCUS}`}>
        {busy === "running" ? "Preparing…" : "Run the close"}
      </button>
    </form>
  );
}

export default function ClosePage() {
  const navigate = useNavigate();
  const [params, setParams] = useSearchParams();
  const thread = params.get("thread");
  const [me, setMe] = useState<string>();
  const [entity, setEntity] = useState("acme-us");
  const [period, setPeriod] = useState("2026-11");
  const [outcome, setOutcome] = useState<CloseOutcome | null>(null);
  const [busy, setBusy] = useState<"" | "loading" | "running" | "deciding">("");
  const [error, setError] = useState<{ message: string; retry: boolean } | null>(null);
  const [notFound, setNotFound] = useState(false);
  const [source, setSource] = useState<Source | null>(null);
  const [active, setActive] = useState(-1);
  const [opened, setOpened] = useState<ReadonlySet<string>>(new Set());
  const [marks, setMarks] = useState<Marks>({});
  const [notes, setNotes] = useState<Notes>({});
  const [copied, setCopied] = useState("");
  const opener = useRef<HTMLElement | null>(null);
  const noteBox = useRef<HTMLTextAreaElement>(null);
  const banner = useRef<HTMLElement>(null);
  const lastWork = useRef<{ kind: "loading" | "running" | "deciding"; work: () => Promise<void> } | null>(null);
  const [focusNote, setFocusNote] = useState(0);
  const [focusEntry, setFocusEntry] = useState<{ id: string } | null>(null);
  const [focusSubmit, setFocusSubmit] = useState(0);
  const [focusResult, setFocusResult] = useState(0);

  const reset = () => {
    setActive(-1);
    setOpened(new Set());
    setMarks({});
    setNotes({});
    setSource(null);
  };
  const run = useCallback(async (kind: "loading" | "running" | "deciding", work: () => Promise<void>) => {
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

  // load on arrival and again for a new persona: the new person sees the thread as themself
  useEffect(() => {
    if (!getToken()) return void navigate("/", { replace: true });
    const load = () => {
      reset();
      setOutcome(null);
      setError(null);
      setNotFound(false);
      getMe().then((p) => setMe(p.user_id), () => setMe(undefined));
      if (thread) void run("loading", async () => setOutcome(await getClose(thread)));
    };
    load();
    window.addEventListener("hr-persona", load);
    return () => window.removeEventListener("hr-persona", load);
  }, [navigate, thread, run]);

  const view = outcome ? viewOf(outcome) : null;
  const pkg = outcome?.status === "awaiting_approval" ? outcome.package : undefined;
  const report = outcome?.report;
  const entries = pkg?.entries ?? [];
  const ids = entries.map((e) => e.id);
  const blockedBy = pkg ? separationBlock(me, pkg.prepared_by) : null;
  const canAct = !!pkg && !blockedBy && !busy;
  const accounts = (pkg ?? report)?.accounts ?? {};
  const t = view ? triage(view) : null;
  const barShown = !!pkg && ids.length > 0;

  // the decision bar sits over the bottom of the page: keep focused and scrolled-to content clear of it
  useEffect(() => {
    if (!barShown) return;
    document.documentElement.style.scrollPaddingBottom = "9rem";
    return () => void (document.documentElement.style.scrollPaddingBottom = "");
  }, [barShown]);

  const show = (s: Source, el: HTMLElement) => {
    opener.current = el;
    setSource(s);
  };
  const closePanel = () => {
    setSource(null);
    opener.current?.focus();
  };
  const select = (i: number) => {
    const next = Math.max(0, Math.min(entries.length - 1, i));
    setActive(next);
    setOpened((o) => new Set(o).add(ids[next]));
    setFocusEntry({ id: ids[next] });
  };
  // opening an entry brings it into view and puts focus on its row; scroll-padding keeps it clear of the bar
  useEffect(() => {
    if (!focusEntry) return;
    const row = document.getElementById(`entry-${focusEntry.id}`);
    row?.focus({ preventScroll: true });
    row?.closest("li")?.scrollIntoView({ block: "nearest" });
  }, [focusEntry]);
  useEffect(() => {
    if (focusNote) noteBox.current?.focus();
  }, [focusNote]);
  useEffect(() => {
    if (focusSubmit) document.getElementById("submit-decision")?.focus();
  }, [focusSubmit]);
  useEffect(() => {
    if (focusResult) banner.current?.focus();
  }, [focusResult]);

  // after a decision, focus moves to the next undecided entry; with none left, to "Submit decision"
  const advance = (fromId: string, nextMarks: Marks, nextNotes: Notes) => {
    const next = nextUndecided(ids, ids.indexOf(fromId), nextMarks, nextNotes);
    if (next) select(ids.indexOf(next));
    else setFocusSubmit((n) => n + 1);
  };
  const mark = (id: string, m: "approve" | "reject") => {
    const next = { ...marks, [id]: m };
    setMarks(next);
    if (m === "reject") setFocusNote((n) => n + 1);
    else advance(id, next, notes);
  };
  const cancelReject = (id: string) => {
    setMarks(({ [id]: _drop, ...rest }) => rest);
    setNotes(({ [id]: _drop, ...rest }) => rest);
    document.getElementById(`entry-${id}`)?.focus();
  };

  useEffect(() => {
    if (!canAct || source) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.ctrlKey || e.metaKey || e.altKey || editable(e.target)) return;
      if (e.key === "j") select(active + 1);
      else if (e.key === "k") select(active - 1);
      else if (e.key === "a" && active >= 0) mark(ids[active], "approve");
      else if (e.key === "r" && active >= 0) mark(ids[active], "reject");
      else return;
      e.preventDefault();
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  });

  const jump = (key: SummaryCount["key"]) => {
    const el = document.getElementById(SECTION_ID[key]);
    el?.scrollIntoView();
    el?.focus({ preventScroll: true });
  };
  const start = (e: React.FormEvent) => {
    e.preventDefault();
    if (!PERIOD.test(period) || !entity.trim()) return setError({ message: "Enter an entity and a period like 2026-11.", retry: false });
    void run("running", async () => {
      const o = await startClose(entity.trim(), period);
      reset();
      setOutcome(o);
      setParams({ thread: o.thread_id });
    });
  };
  const submit = () =>
    void run("deciding", async () => {
      const d = buildDecision(ids, marks, notes);
      setOutcome(await decideClose(outcome!.thread_id, d.approved, d.rejected));
      reset();
      setFocusResult((n) => n + 1);
    });
  const copy = (text: string) =>
    navigator.clipboard.writeText(text).then(() => setCopied("Copied"), () => setCopied("Could not copy; select the id and copy it by hand"));

  const amount = (f: CloseFinding) => {
    const a = findingAmount(f);
    return (
      <>
        <button onClick={(e) => show(findingSource(f), e.currentTarget)} className={`rounded font-mono underline decoration-dotted ${FOCUS}`}>
          {a.amount}
        </button>{" "}
        {a.words}
      </>
    );
  };
  // A ranked item says why a model put it first; the reasons open in the same panel as every other source.
  const lookChip = (title: string, a?: Attention) =>
    a && (
      <button onClick={(e) => show(attentionSource(title, a), e.currentTarget)} className={`rounded bg-sky-100 px-1.5 py-0.5 text-xs font-medium text-sky-900 dark:bg-sky-900/50 dark:text-sky-100 ${FOCUS}`}>
        Look here first
      </button>
    );
  const findingCard = (f: CloseFinding) => (
    <li key={f.id} className={CARD}>
      <p className="flex flex-wrap items-center gap-2">
        <Chip tone={LEVEL_TONE[f.level]}>{LEVEL_LABEL[f.level]}</Chip>
        {f.flags.map((g) => (
          <Chip key={g} tone="blue">Guardrail: {g}</Chip>
        ))}
        {lookChip(f.kind.replaceAll("_", " "), f.attention)}
      </p>
      <p className="font-medium">{amount(f)}</p>
      <p className="break-words text-neutral-700 dark:text-neutral-300">{f.summary}</p>
    </li>
  );
  const explanation = (c: Commentary) => {
    const label = accountLabel(c.account, accounts);
    return (
      <li key={c.account} className={CARD}>
        <p className="flex flex-wrap items-center gap-2 font-medium">
          {label}
          {lookChip(label, c.attention)}
        </p>
        {c.grounded ? (
          <ul className="space-y-1">
            {explanationLines(c.text).map((l, i) => (
              <li key={i} className="break-words">
                {l.text}
                {l.markers.map((n) => (
                  <button key={n} aria-label={`Open source ${n}`} onClick={(e) => show(commentarySource(c, accounts, n), e.currentTarget)} className={`ml-1 rounded px-0.5 text-blue-800 underline dark:text-blue-300 ${FOCUS}`}>
                    [{n}]
                  </button>
                ))}
              </li>
            ))}
          </ul>
        ) : (
          <p className="break-words">
            <Chip tone="red">Withheld</Chip> The explanation did not pass verification, so it is not shown. A person writes this one.
          </p>
        )}
        {explanationNotes(c).map((n) => (
          <Remembered key={`${n.period}-${n.quote}`} {...n} />
        ))}
        <button onClick={(e) => show(commentarySource(c, accounts), e.currentTarget)} className={`rounded text-xs underline ${FOCUS}`}>
          Sources ({c.citations.length})
        </button>
      </li>
    );
  };

  const entryCard = (e: CloseEntry, i: number) => {
    const isOpen = pkg ? i === active : true;
    const m = marks[e.id];
    const total = lineTotals(e.lines);
    const yearEnd = isYearEndEntry(e);
    const memory = earlierNotes(e);
    const posted = report?.posted.find((p) => p.id === e.id);
    const state = pkg ? entryState(e.id, opened, marks, notes) : posted ? (posted.ok ? { label: "Posted", tone: "green" as Tone } : { label: "Refused", tone: "red" as Tone }) : { label: "Not posted: still a draft", tone: "amber" as Tone };
    return (
      <li key={e.id} className={`min-w-0 scroll-mt-4 rounded border bg-white dark:bg-neutral-900 ${pkg && i === active ? "border-blue-500" : "border-neutral-200 dark:border-neutral-800"}`}>
        <button
          id={`entry-${e.id}`}
          aria-expanded={isOpen}
          disabled={!pkg}
          onClick={() => select(i)}
          className={`flex w-full items-start gap-2 p-3 text-left text-sm disabled:cursor-default ${FOCUS}`}
        >
          <span aria-hidden className={`mt-0.5 shrink-0 text-neutral-600 transition-transform dark:text-neutral-400 ${isOpen ? "rotate-90" : ""}`}>▸</span>
          <span className="flex min-w-0 flex-1 flex-wrap items-center gap-x-3 gap-y-1">
            {yearEnd && <Chip tone="blue" className="basis-full">{entryHeading(e)}</Chip>}
            <span className="min-w-0 flex-1 basis-56 break-words font-medium">{e.memo}</span>
            <span className="font-mono tabular-nums">{usd(total.debit)}</span>
            <Chip tone={state.tone}>{state.label}</Chip>
            {memory.chip && <Chip tone="neutral">{memory.chip}</Chip>}
            {pkg && <span className="text-xs font-medium text-blue-800 underline dark:text-blue-300">{isOpen ? "Hide" : "Review"}</span>}
          </span>
        </button>
        {isOpen && (
          <div className="space-y-2 border-t border-neutral-200 p-3 dark:border-neutral-800">
            <p className="break-words text-sm">{e.why}</p>
            {memory.notes.map((n) => (
              <Remembered key={`${n.period}-${n.quote}`} {...n} />
            ))}
            <button onClick={(ev) => show(entrySource(e, view?.findings ?? []), ev.currentTarget)} className={`rounded text-xs underline ${FOCUS}`}>
              Source record{e.finding ? ` (${e.finding.kind.replaceAll("_", " ")})` : ""}
            </button>
            <JournalTable lines={e.lines} balances={e.balances} accounts={accounts} onFigure={(el) => show(entrySource(e, view?.findings ?? []), el)} />
            {pkg && (
              <div className="flex flex-wrap items-start gap-2">
                <button disabled={!canAct} onClick={() => mark(e.id, "approve")} className={`rounded bg-green-700 px-3 py-1.5 text-sm font-medium text-white hover:bg-green-800 disabled:opacity-50 ${FOCUS}`}>
                  Approve (a)
                </button>
                <button disabled={!canAct} onClick={() => mark(e.id, "reject")} className={`rounded bg-red-700 px-3 py-1.5 text-sm font-medium text-white hover:bg-red-800 disabled:opacity-50 ${FOCUS}`}>
                  Reject (r)
                </button>
                {m === "reject" && (
                  <div className="w-full space-y-2">
                    <label className="block text-sm">
                      Why reject? (required, Escape cancels)
                      <textarea
                        ref={noteBox}
                        value={notes[e.id] ?? ""}
                        maxLength={500}
                        rows={2}
                        onChange={(ev) => setNotes((n) => ({ ...n, [e.id]: ev.target.value }))}
                        onKeyDown={(ev) => {
                          if (ev.key === "Escape") cancelReject(e.id);
                          else if (ev.key === "Enter" && (ev.ctrlKey || ev.metaKey) && isDecided(e.id, marks, notes)) advance(e.id, marks, notes);
                        }}
                        className={FIELD}
                      />
                    </label>
                    <button disabled={!isDecided(e.id, marks, notes)} onClick={() => advance(e.id, marks, notes)} className={`rounded border border-red-700 px-3 py-1.5 text-sm font-medium text-red-900 disabled:opacity-50 dark:text-red-200 ${FOCUS}`}>
                      Save rejection and continue
                    </button>
                  </div>
                )}
              </div>
            )}
          </div>
        )}
      </li>
    );
  };

  const ready = outcome && busy !== "running" && busy !== "loading";
  const meta = (report ?? pkg) ?? null;
  const preparedBy = pkg?.prepared_by ?? report?.entries[0]?.prepared_by;
  const pill = outcome && t ? statusPill(outcome.status, t.blockers.length, !!blockedBy) : null;
  const result = report ? resultBanner(report) : null;
  const traceId = outcome?.trace_id ?? report?.trace_id;
  const release = releaseLine((pkg ?? report)?.agent_version, (pkg ?? report)?.release);
  const counts = decisionCounts(ids, marks, notes);

  return (
    <div className={`space-y-5 ${barShown ? "pb-40" : ""} ${source ? "sm:pr-96" : ""}`}>
      <div>
        <h1 className="text-xl font-semibold">Month-end close</h1>
        <p className="text-sm text-neutral-600 dark:text-neutral-400">Every figure with a dotted underline opens the record it was computed from.</p>
      </div>

      <p role="status" aria-live="polite" className={busy ? "text-sm text-neutral-700 dark:text-neutral-300" : "sr-only"}>
        {busy === "loading" && "Loading the close…"}
        {busy === "running" && "Reconciling bank and payables…"}
        {busy === "deciding" && "Posting your decision. Waiting for the ledger…"}
        {!busy && pill && `Status: ${pill.label}`}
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
            <button onClick={() => lastWork.current && void run(lastWork.current.kind, lastWork.current.work)} className={`rounded border border-red-700 px-3 py-1 font-medium ${FOCUS}`}>
              Try again
            </button>
          )}
        </div>
      )}

      {!outcome && (
        <section aria-label="Start a close" className="space-y-3 rounded border border-neutral-200 bg-white p-4 dark:border-neutral-800 dark:bg-neutral-900">
          <p className="text-sm">{busy || error || notFound ? "Prepare a close for an entity and period." : "No close is open. Prepare one for an entity and period; an approver reviews it before anything posts."}</p>
          <StartForm entity={entity} period={period} busy={busy} setEntity={setEntity} setPeriod={setPeriod} onSubmit={start} />
        </section>
      )}

      {ready && result && (
        <section ref={banner} tabIndex={-1} aria-label="Result" className={`space-y-2 rounded border-l-4 p-4 focus:outline-none focus-visible:outline-2 focus-visible:outline-blue-600 ${BANNER[result.tone]}`}>
          <h2 className="text-lg font-semibold">{result.title}</h2>
          {report!.entries.length > 0 && (
            <ul className="space-y-1 text-sm">
              {report!.entries.map((e) => {
                const p = report!.posted.find((x) => x.id === e.id);
                const w = p && !p.ok ? outcomeWords(p.error) : null;
                return (
                  <li key={e.id} className="break-words">
                    <Chip tone={p ? (p.ok ? "green" : "red") : "amber"}>{p ? (p.ok ? "Posted" : "Refused") : "Not posted"}</Chip> <span className="font-medium">{e.memo}</span>
                    {w ? <> — {w.words} <span className="text-xs text-neutral-600 dark:text-neutral-400">({w.code})</span></> : !p && " — not approved, so it stays a draft."}
                  </li>
                );
              })}
            </ul>
          )}
          {report!.carried_forward.length > 0 && (
            <div className="text-sm">
              <p className="font-medium">Carried forward to a person</p>
              <ul className="ml-4 list-disc">{report!.carried_forward.map((c) => <li key={c} className="break-words">{c}</li>)}</ul>
            </div>
          )}
          <p className="text-sm"><span className="font-medium">What to do next:</span> {result.next}</p>
          {touchedAccounts(report!.entries).length > 0 && Object.keys(report!.adjusted_trial_balance).length > 0 && (
            <>
              <BalanceTable
                caption="Balances before and after posting, for the accounts the entries touch"
                rows={touchedAccounts(report!.entries).map((a) => ({ key: a, label: accountLabel(a, accounts), before: report!.unadjusted_trial_balance[a] ?? 0, after: report!.adjusted_trial_balance[a] ?? 0 }))}
                onAfter={(r, el) => show(accountSource(r.key, report!.entries, r.before, r.after), el)}
              />
              <p className="text-sm">{report!.trial_balance_sums_to_zero ? "✓ The trial balance sums to zero." : "✗ The trial balance does not sum to zero."}</p>
            </>
          )}
          {report!.reason && report!.status !== "closed" && <p className="break-words text-xs text-neutral-600 dark:text-neutral-400">Ledger reason: {refusalText(report!.reason)}</p>}
        </section>
      )}

      {ready && meta && pill && t && (
        <SummaryStrip heading={`${periodLabel(meta.period)} · ${meta.entity}`} pill={pill} preparedBy={preparedBy} counts={summaryCounts(t, !!pkg)} onJump={jump} />
      )}

      {outcome && (
        <details key={outcome.thread_id} className="rounded border border-neutral-200 bg-white text-sm dark:border-neutral-800 dark:bg-neutral-900">
          <summary className={`cursor-pointer rounded p-3 font-medium ${FOCUS}`}>Start another close</summary>
          <div className="p-3 pt-0">
            <StartForm entity={entity} period={period} busy={busy} setEntity={setEntity} setPeriod={setPeriod} onSubmit={start} />
          </div>
        </details>
      )}

      {ready && t && (
        <>
          {t.blockers.length > 0 && (
            <Section id={SECTION_ID.blockers} title="Blocks the close" count={t.blockers.length} empty="">
              <ul className="space-y-2">{t.blockers.map(findingCard)}</ul>
            </Section>
          )}
          <Section id={SECTION_ID.entries} title={pkg ? "Entries to approve" : "Entries"} count={t.entries.length} empty="No entries were drafted.">
            {pkg?.review.year_end && (
              <p role="note" className="mb-2 break-words rounded border border-indigo-300 bg-indigo-50 p-3 text-sm text-indigo-900 dark:border-indigo-700 dark:bg-indigo-950/40 dark:text-indigo-100">
                Year-end closing entry {pkg.review.year_end.closing_entry}: {pkg.review.year_end.why}
              </p>
            )}
            {pkg && Object.keys(pkg.trial_balance.before).length > 0 && (
              <div className="mb-2">
                <BalanceTable
                  caption={`Balances before and after all ${ids.length} entries`}
                  rows={Object.keys(pkg.trial_balance.before).map((a) => ({ key: a, label: accountLabel(a, pkg.accounts), before: pkg.trial_balance.before[a], after: pkg.trial_balance.after[a] }))}
                />
              </div>
            )}
            <ol className="space-y-2">{t.entries.map(entryCard)}</ol>
          </Section>
          <Section id={SECTION_ID.people} title="Needs a person" count={t.people.length} empty="Nothing needs a person.">
            <ul className="space-y-2">{t.people.map(findingCard)}</ul>
          </Section>
          <Section id={SECTION_ID.timing} title="Timing, no entry" count={t.timing.length} empty="No timing items.">
            <ul className="space-y-2">{t.timing.map(findingCard)}</ul>
          </Section>
          <Section title="Explanations" count={t.explanations.length} empty="No variance needed an explanation.">
            <ul className="space-y-2">{t.explanations.map(explanation)}</ul>
          </Section>
          {pkg && pkg.review.remaining_variances.length > 0 && (
            <Section title="Still unexplained" count={pkg.review.remaining_variances.length} empty="">
              <ul className="space-y-1 text-sm">
                {pkg.review.remaining_variances.map((v) => (
                  <li key={v.account} className="break-words">
                    {accountLabel(v.account, pkg.accounts)}:{" "}
                    <button onClick={(e) => show(varianceSource(v), e.currentTarget)} className={`rounded font-mono underline decoration-dotted ${FOCUS}`}>
                      {drCr(v.change_cents)}
                    </button>{" "}
                    change against last month
                  </li>
                ))}
              </ul>
            </Section>
          )}
          {pkg?.review.worth_a_look && (
            <Section title="Worth a look" count={pkg.review.worth_a_look.items.length} empty={pkg.review.worth_a_look.note || "Nothing stood out."}>
              <p className="text-sm text-neutral-700 dark:text-neutral-300">{SUGGESTION}</p>
              <ul className="space-y-2">
                {pkg.review.worth_a_look.items.map((i) => (
                  <li key={`${i.account}-${i.date}-${i.amount_cents}`} className={CARD}>
                    <p className="break-words">
                      {accountLabel(i.account, pkg.accounts)} · <Time iso={i.date} /> ·{" "}
                      <button onClick={(e) => show(worthSource(i, pkg.review.worth_a_look!.scorer), e.currentTarget)} className={`rounded font-mono underline decoration-dotted ${FOCUS}`}>
                        {drCr(i.amount_cents)}
                      </button>
                    </p>
                    <ul className="ml-4 list-disc break-words">{i.attention.reasons.map((r) => <li key={r}>{r}</li>)}</ul>
                  </li>
                ))}
              </ul>
              {pkg.review.worth_a_look.scorer && (
                <p className="break-words text-xs text-neutral-600 dark:text-neutral-400">
                  Scored by {pkg.review.worth_a_look.scorer.name}, fitted on {pkg.review.worth_a_look.scorer.history_lines} lines of history: {pkg.review.worth_a_look.scorer.history_source}.
                </p>
              )}
            </Section>
          )}
        </>
      )}

      {ready && (release || traceId) && (
        <details className="rounded border border-neutral-200 bg-white text-sm dark:border-neutral-800 dark:bg-neutral-900">
          <summary className={`cursor-pointer rounded p-3 font-medium ${FOCUS}`}>Run details</summary>
          <dl className="space-y-2 p-3 pt-0">
            {release && (
              <div>
                <dt className="text-neutral-600 dark:text-neutral-400">Agent and release</dt>
                <dd className="break-words">{release}</dd>
              </div>
            )}
            {traceId && (
              <div>
                <dt className="text-neutral-600 dark:text-neutral-400">Trace id</dt>
                <dd className="flex flex-wrap items-center gap-2">
                  <span className="break-all font-mono">{traceId}</span>
                  <button onClick={() => void copy(traceId)} className={`rounded border border-neutral-400 px-2 py-0.5 text-xs ${FOCUS}`}>Copy</button>
                  <span role="status" className="text-xs text-neutral-600 dark:text-neutral-400">{copied}</span>
                </dd>
              </div>
            )}
          </dl>
        </details>
      )}

      {source && <SourcePanel source={source} onClose={closePanel} />}
      {barShown && ready && (
        <DecisionBar
          counts={counts}
          locked={blockedBy ? `${blockedBy} Switch to another approver to decide.` : null}
          canAct={canAct}
          allOpened={allOpened(ids, opened)}
          openedText={`Open every entry before approving them all (${opened.size} of ${ids.length} opened).`}
          busy={busy === "deciding"}
          ready={readyToSubmit(ids, marks, notes)}
          rightOffset={!!source}
          onApproveRest={() => {
            setMarks(approveRemaining(ids, marks, notes));
            setFocusSubmit((n) => n + 1);
          }}
          onSubmit={submit}
        />
      )}
    </div>
  );
}
