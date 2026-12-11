// The month-end close screen: URL state, selection, keyboard shortcuts and submitting a decision. Rendering lives in components/close/;
// loading and retry live in lib/useCloseReview.ts; the rules live in lib/closeDecision.ts (marks, counts) and lib/close.ts (triage, wording).
import { flushSync } from "react-dom";
import { useSearchParams } from "react-router-dom";
import { useEffect, useRef, useState } from "react";
import { PassiveHint } from "@/components/Hint";
import CloseEntryCard from "@/components/close/CloseEntryCard";
import CloseNotices from "@/components/close/CloseNotices";
import CloseResult from "@/components/close/CloseResult";
import CloseStartForm from "@/components/close/CloseStartForm";
import DecisionBar from "@/components/close/DecisionBar";
import EntriesOverview from "@/components/close/EntriesOverview";
import ExplanationCard from "@/components/close/ExplanationCard";
import FindingCard from "@/components/close/FindingCard";
import PostedEarlier from "@/components/close/PostedEarlier";
import ReviewExtras from "@/components/close/ReviewExtras";
import RunDetails from "@/components/close/RunDetails";
import Section from "@/components/close/Section";
import SourcePanel from "@/components/close/SourcePanel";
import { FOCUS } from "@/components/close/styles";
import SummaryStrip from "@/components/close/SummaryStrip";
import { decideClose, startClose } from "@/lib/api";
import { allOpened, approveRemaining, buildDecision, canSubmit, decisionCounts, isDecided, nextUndecided, separationBlock, type Marks, type Notes } from "@/lib/closeDecision";
import { entryState, periodLabel, postedState, releaseLine, resultBanner, statusPill, summaryCounts, triage, viewOf, type SummaryCount } from "@/lib/close";
import type { Source } from "@/lib/closeSources";
import { monthIssue } from "@/lib/periods";
import { useCloseReview } from "@/lib/useCloseReview";
import { useStartChoice } from "@/lib/useStartChoice";
import { useFocusRequest } from "@/lib/useFocusRequest";

const PERIOD = /^\d{4}-(0[1-9]|1[0-2])$/; // mirrors PERIOD_PATTERN in close/books.py; the server checks it again
const SECTION_ID: Record<SummaryCount["key"], string> = { blockers: "sec-blockers", entries: "sec-entries", people: "sec-people", timing: "sec-timing" };
const editable = (t: EventTarget | null) => t instanceof HTMLElement && ["INPUT", "TEXTAREA", "SELECT"].includes(t.tagName);

// State flow, one step per owner:
//   URL `?thread=` and the signed-in persona -> lib/useCloseReview.ts reloads on a thread or `hr-persona` change;
//   atomic load -> lib/closeFlow.ts applies identity and package together, and lib/latestOnly.ts drops a stale load;
//   local decision marks and notes -> this page's state, with the rules in lib/closeDecision.ts (nothing is sent yet);
//   atomic submit -> `run("deciding", ...)` in the same closeFlow, which replaces the package with the report;
//   focus moves to the result -> `reset()` clears the marks, then lib/useFocusRequest.ts focuses the result banner.
// The entity and month a new close starts from are lib/useStartChoice.ts.
export default function ClosePage() {
  const [params, setParams] = useSearchParams();
  const thread = params.get("thread");
  const { menu, entity, period, custom, setEntity, setPeriod, setCustom } = useStartChoice();
  const [source, setSource] = useState<Source | null>(null);
  const [active, setActive] = useState(-1);
  const [opened, setOpened] = useState<ReadonlySet<string>>(new Set());
  const [marks, setMarks] = useState<Marks>({});
  const [notes, setNotes] = useState<Notes>({});
  const opener = useRef<HTMLElement | null>(null);
  const noteBox = useRef<HTMLTextAreaElement>(null);
  const banner = useRef<HTMLElement>(null);
  const focusNote = useFocusRequest(() => noteBox.current?.focus());
  const focusSubmit = useFocusRequest(() => document.getElementById("submit-decision")?.focus());
  const focusResult = useFocusRequest(() => banner.current?.focus());
  const [focusEntry, setFocusEntry] = useState<{ id: string } | null>(null);

  const reset = () => {
    setActive(-1);
    setOpened(new Set());
    setMarks({});
    setNotes({});
    setSource(null);
  };
  const { me, outcome, busy, error, setError, notFound, run, retry } = useCloseReview(thread, reset);

  const view = outcome ? viewOf(outcome) : null;
  const pkg = outcome?.status === "awaiting_approval" ? outcome.package : undefined;
  const report = outcome?.report;
  const entries = pkg?.entries ?? [];
  const ids = entries.map((e) => e.id);
  const blockedBy = pkg ? separationBlock(me, pkg.prepared_by) : null;
  const canAct = !!pkg && !blockedBy && !busy;
  const accounts = (pkg ?? report)?.accounts ?? {};
  const t = view ? triage(view) : null;
  const barShown = !!pkg;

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
    flushSync(() => setSource(null)); // the modal dialog must be gone before focus can return to the figure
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

  // after a decision, focus moves to the next undecided entry; with none left, to "Submit decision"
  const advance = (fromId: string, nextMarks: Marks, nextNotes: Notes) => {
    const next = nextUndecided(ids, ids.indexOf(fromId), nextMarks, nextNotes);
    if (next) select(ids.indexOf(next));
    else focusSubmit();
  };
  const mark = (id: string, m: "approve" | "reject") => {
    const next = { ...marks, [id]: m };
    setMarks(next);
    if (m === "reject") focusNote();
    else advance(id, next, notes);
  };
  const cancelReject = (id: string) => {
    setMarks(({ [id]: _drop, ...rest }) => rest);
    setNotes(({ [id]: _drop, ...rest }) => rest);
    document.getElementById(`entry-${id}`)?.focus();
  };

  useEffect(() => {
    if (!canAct || source || !ids.length) return;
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
    const issue = custom ? monthIssue(period, menu?.generate ?? null) : "";
    if (issue) return setError({ message: issue, retry: false });
    void run("running", () => startClose(entity.trim(), period)).then((o) => {
      if (!o) return;
      reset();
      setParams({ thread: o.thread_id });
    });
  };
  const submit = () => {
    const d = buildDecision(ids, marks, notes);
    void run("deciding", () => decideClose(outcome!.thread_id, d.approved, d.rejected)).then((o) => {
      if (!o) return;
      reset();
      focusResult();
    });
  };

  const ready = outcome && busy !== "running" && busy !== "loading";
  const meta = (report ?? pkg) ?? null;
  const pill = outcome && t ? statusPill(outcome.status, t.blockers.length, !!blockedBy) : null;
  const release = releaseLine((pkg ?? report)?.agent_version, (pkg ?? report)?.release);
  const traceId = outcome?.trace_id ?? report?.trace_id;
  const startForm = <CloseStartForm menu={menu} entity={entity} period={period} custom={custom} busy={busy} setEntity={setEntity} setPeriod={setPeriod} setCustom={setCustom} onSubmit={start} />;
  const finding = (f: Parameters<typeof FindingCard>[0]["finding"]) => <FindingCard key={f.id} finding={f} onShow={show} />;

  return (
    <div className={`space-y-5 ${barShown ? "pb-40" : ""} ${source ? "sm:pr-96" : ""}`}>
      <div>
        <h1 className="text-xl font-semibold">Month-end close</h1>
        <p className="text-sm text-neutral-600 dark:text-neutral-400">Every figure with a dotted underline opens the record it was computed from.</p>
      </div>

      <CloseNotices busy={busy} status={pill ? `Status: ${pill.label}` : undefined} notFound={notFound} error={error} onRetry={retry} />

      {!outcome && (
        <section aria-label="Start a close" className="space-y-3 rounded border border-neutral-200 bg-white p-4 dark:border-neutral-800 dark:bg-neutral-900">
          <p className="text-sm">{busy || error || notFound ? "Prepare a close for an entity and period." : "No close is open. Prepare one for an entity and period; an approver reviews it before anything posts."}</p>
          {startForm}
        </section>
      )}

      {ready && report && <CloseResult report={report} banner={resultBanner(report)} accounts={accounts} bannerRef={banner} onShow={show} />}

      {ready && meta && pill && t && (
        <SummaryStrip heading={`${periodLabel(meta.period)} · ${meta.entity}`} pill={pill} preparedBy={pkg?.prepared_by ?? report?.entries[0]?.prepared_by} synthetic={meta.books_source?.kind === "generated" ? meta.books_source : undefined} counts={summaryCounts(t, !!pkg)} onJump={jump} />
      )}

      {outcome && (
        <details key={outcome.thread_id} className="rounded border border-neutral-200 bg-white text-sm dark:border-neutral-800 dark:bg-neutral-900">
          <summary className={`cursor-pointer rounded p-3 font-medium ${FOCUS}`}><PassiveHint k="close.startAnother">Start another close</PassiveHint></summary>
          <div className="p-3 pt-0">{startForm}</div>
        </details>
      )}

      {ready && t && (
        <>
          {t.blockers.length > 0 && (
            <Section id={SECTION_ID.blockers} title="Blocks the close" count={t.blockers.length} empty="">
              <ul className="space-y-2">{t.blockers.map(finding)}</ul>
            </Section>
          )}
          <Section id={SECTION_ID.entries} title={pkg ? "Entries to approve" : "Entries"} count={t.entries.length} empty="No entries were drafted.">
            {pkg && <EntriesOverview pkg={pkg} />}
            <ol className="space-y-2">
              {t.entries.map((e, i) => (
                <CloseEntryCard
                  key={e.id}
                  entry={e}
                  open={pkg ? i === active : true}
                  deciding={!!pkg}
                  active={i === active}
                  state={pkg ? entryState(e.id, opened, marks, notes) : postedState(report, e.id)}
                  findings={view?.findings ?? []}
                  accounts={accounts}
                  mark={marks[e.id]}
                  note={notes[e.id] ?? ""}
                  noteSaved={isDecided(e.id, marks, notes)}
                  canAct={canAct}
                  lock={blockedBy ? "common.preparerLocked" : busy ? "common.busy" : null}
                  noteRef={noteBox}
                  onSelect={() => select(i)}
                  onShow={show}
                  onMark={(m) => mark(e.id, m)}
                  onNote={(text) => setNotes((n) => ({ ...n, [e.id]: text }))}
                  onCancelReject={() => cancelReject(e.id)}
                  onSaveNote={() => advance(e.id, marks, notes)}
                />
              ))}
            </ol>
          </Section>
          {(pkg ?? report) && <PostedEarlier entries={(pkg ?? report)!.posted_earlier} accounts={accounts} onShow={show} />}
          <Section id={SECTION_ID.people} title="Needs a person" count={t.people.length} empty="Nothing needs a person.">
            <ul className="space-y-2">{t.people.map(finding)}</ul>
          </Section>
          <Section id={SECTION_ID.timing} title="Timing, no entry" count={t.timing.length} empty="No timing items.">
            <ul className="space-y-2">{t.timing.map(finding)}</ul>
          </Section>
          <Section title="Explanations" count={t.explanations.length} empty="No variance needed an explanation.">
            <ul className="space-y-2">{t.explanations.map((c) => <ExplanationCard key={c.account} commentary={c} accounts={accounts} onShow={show} />)}</ul>
          </Section>
          {pkg && <ReviewExtras pkg={pkg} onShow={show} />}
        </>
      )}

      {ready && (release || traceId) && <RunDetails release={release} traceId={traceId} />}

      {source && <SourcePanel source={source} onClose={closePanel} />}
      {barShown && ready && (
        <DecisionBar
          counts={decisionCounts(ids, marks, notes)}
          locked={blockedBy ? `${blockedBy} Switch to another approver to decide.` : null}
          canAct={canAct}
          allOpened={allOpened(ids, opened)}
          openedText={`Open every entry before approving them all (${opened.size} of ${ids.length} opened).`}
          busy={busy === "deciding"}
          ready={canSubmit(ids, marks, notes)}
          empty={ids.length === 0}
          rightOffset={!!source}
          onApproveRest={() => {
            setMarks(approveRemaining(ids, marks, notes));
            focusSubmit();
          }}
          onSubmit={submit}
        />
      )}
    </div>
  );
}
