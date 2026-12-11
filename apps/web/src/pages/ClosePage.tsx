// The month-end close screen: URL state, selection, keyboard shortcuts and submitting a decision, laid out as a three-pane
// workspace (months, the close document, the decision rail). Rendering lives in components/close/; loading and retry live in
// lib/useCloseReview.ts; the rules live in lib/closeDecision.ts (marks, counts), lib/close.ts (triage, wording) and
// lib/closeGate.ts (the rail's sentence and tiles).
import { flushSync } from "react-dom";
import { useSearchParams } from "react-router-dom";
import { useEffect, useEffectEvent, useRef, useState } from "react";
import CloseEngineeringDrawer from "@/components/close/CloseEngineeringDrawer";
import CloseEntryCard from "@/components/close/CloseEntryCard";
import CloseHeader from "@/components/close/CloseHeader";
import CloseNotices from "@/components/close/CloseNotices";
import CloseResult from "@/components/close/CloseResult";
import CloseStartForm from "@/components/close/CloseStartForm";
import EntriesOverview, { YearEndNote } from "@/components/close/EntriesOverview";
import ExplanationCard from "@/components/close/ExplanationCard";
import FindingCard from "@/components/close/FindingCard";
import GateRail from "@/components/close/GateRail";
import PeriodRail, { GENERATE } from "@/components/close/PeriodRail";
import PostedEarlier from "@/components/close/PostedEarlier";
import ReviewExtras from "@/components/close/ReviewExtras";
import Section from "@/components/close/Section";
import SourcePanel from "@/components/close/SourcePanel";
import { AUTH_MODE, PERSONAS, decideClose, errorMessage, startClose, switchPersona } from "@/lib/api";
import { allOpened, approveRemaining, buildDecision, canSubmit, decisionCounts, isDecided, nextUndecided, separationBlock, type Marks, type Notes } from "@/lib/closeDecision";
import { entryState, periodLabel, postedState, resultBanner, statusPill, triage, viewOf, type SummaryCount } from "@/lib/close";
import { pendingGate, personName, reportGate, statusTiles, type Gate } from "@/lib/closeGate";
import type { Source } from "@/lib/closeSources";
import { useEngineering } from "@/lib/engineering";
import { totalText } from "@/lib/money";
import { labelFor, monthIssue } from "@/lib/periods";
import { useCloseReview } from "@/lib/useCloseReview";
import { useStartChoice } from "@/lib/useStartChoice";
import { useFocusRequest } from "@/lib/useFocusRequest";

const PERIOD = /^\d{4}-(0[1-9]|1[0-2])$/; // mirrors PERIOD_PATTERN in close/books.py; the server checks it again
const SECTION_ID: Record<SummaryCount["key"], string> = { blockers: "sec-blockers", entries: "sec-entries", people: "sec-people", timing: "sec-timing" };
const editable = (t: EventTarget | null) => t instanceof HTMLElement && ["INPUT", "TEXTAREA", "SELECT"].includes(t.tagName);
// The person who may approve, offered by name when the preparer is looking. Only the demo's persona switcher can switch.
const APPROVER = AUTH_MODE === "local" ? (PERSONAS.find((p) => p.role === "operations admin")?.user ?? null) : null;
const LIST = "divide-y divide-rule overflow-hidden rounded-card border border-rule";

// State flow, one step per owner:
//   URL `?thread=` and the signed-in persona -> lib/useCloseReview.ts reloads on a thread or `hr-persona` change;
//   URL `?entity=&period=` (a link from elsewhere) or a month picked in the rail -> `openMonth`: the month's latest close
//     from GET /close/periods opens by its thread, else the close starts; both end in `?thread=`;
//   atomic load -> lib/closeFlow.ts applies identity and package together, and lib/latestOnly.ts drops a stale load;
//   local decision marks and notes -> this page's state, with the rules in lib/closeDecision.ts (nothing is sent yet);
//   atomic submit -> `run("deciding", ...)` in the same closeFlow, which replaces the package with the report;
//   focus moves to the result -> `reset()` clears the marks, then lib/useFocusRequest.ts focuses the result banner.
// The entity and month a new close starts from are lib/useStartChoice.ts.
export default function ClosePage() {
  const [params, setParams] = useSearchParams();
  const thread = params.get("thread");
  const linkEntity = params.get("entity");
  const linkPeriod = params.get("period");
  const { menu, entity, period, custom, setEntity, setPeriod, setCustom, reload } = useStartChoice();
  const engineering = useEngineering();
  const [source, setSource] = useState<Source | null>(null);
  const [how, setHow] = useState(false);
  const [sent, setSent] = useState<{ thread: string; rejected: Record<string, string> } | null>(null); // reasons the report does not echo
  const [active, setActive] = useState(-1);
  const [opened, setOpened] = useState<ReadonlySet<string>>(new Set());
  const [marks, setMarks] = useState<Marks>({});
  const [notes, setNotes] = useState<Notes>({});
  const opener = useRef<HTMLElement | null>(null);
  const howButton = useRef<HTMLButtonElement>(null);
  const noteBox = useRef<HTMLTextAreaElement>(null);
  const banner = useRef<HTMLElement>(null);
  const linked = useRef("");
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
  const meta = (report ?? pkg) ?? null;

  // the decision bar sits over the bottom of a narrow screen: keep focused and scrolled-to content clear of its one row
  useEffect(() => {
    if (!pkg) return;
    document.documentElement.style.scrollPaddingBottom = "5rem";
    return () => void (document.documentElement.style.scrollPaddingBottom = "");
  }, [pkg]);

  // a package shows its first entry open until another is chosen, so that one counts as opened
  const current = active < 0 && ids.length ? 0 : active;
  const seen = current === 0 && ids.length ? new Set(opened).add(ids[0]) : opened;

  const runClose = (e: string, p: string) =>
    void run("running", () => startClose(e, p)).then((o) => {
      if (!o) return;
      reset();
      setParams({ thread: o.thread_id });
      reload();
    });
  /** A month's latest close opens by its thread; a month with none is started. One path for the rail and for links. */
  const openMonth = (e: string, p: string) => {
    setEntity(e);
    setPeriod(p);
    const latest = menu?.entities.find((x) => x.entity === e)?.periods.find((x) => x.period === p)?.thread_id;
    if (latest) {
      if (latest !== thread) setParams({ thread: latest });
    } else if (PERIOD.test(p) && e.trim()) runClose(e.trim(), p);
    else setError({ message: "Enter an entity and a period like 2026-11.", retry: false });
  };
  // a link like /close?entity=acme-us&period=2026-11 opens or starts that month once, after the month list has loaded
  const openLink = useEffectEvent((e: string, p: string) => openMonth(e, p));
  useEffect(() => {
    if (thread || !linkEntity || !linkPeriod || menu === undefined) return;
    const key = `${linkEntity}|${linkPeriod}`;
    if (linked.current === key) return;
    linked.current = key;
    openLink(linkEntity, linkPeriod);
  }, [thread, linkEntity, linkPeriod, menu]);

  const show = (s: Source, el: HTMLElement) => {
    opener.current = el;
    setSource(s);
  };
  const closePanel = () => {
    flushSync(() => setSource(null)); // the modal dialog must be gone before focus can return to the figure
    opener.current?.focus();
  };
  const closeHow = () => {
    flushSync(() => setHow(false));
    howButton.current?.focus();
  };
  const select = (i: number) => {
    const next = Math.max(0, Math.min(entries.length - 1, i));
    setActive(next);
    setOpened(new Set(seen).add(ids[next]));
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
    if (!canAct || source || how || !ids.length) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.ctrlKey || e.metaKey || e.altKey || editable(e.target)) return;
      if (e.key === "j") select(current + 1);
      else if (e.key === "k") select(current - 1);
      else if (e.key === "a" && current >= 0) mark(ids[current], "approve");
      else if (e.key === "r" && current >= 0) mark(ids[current], "reject");
      else return;
      e.preventDefault();
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  });

  const jump = (key: SummaryCount["key"]) => {
    const el = document.getElementById(SECTION_ID[key]);
    const folded = el?.querySelector<HTMLDetailsElement>(":scope > details");
    if (folded) folded.open = true; // a collapsed section opens when its tile is chosen
    el?.scrollIntoView();
    el?.focus({ preventScroll: true });
  };
  const start = (e: React.FormEvent) => {
    e.preventDefault();
    if (!PERIOD.test(period) || !entity.trim()) return setError({ message: "Enter an entity and a period like 2026-11.", retry: false });
    const issue = custom ? monthIssue(period, menu?.generate ?? null) : "";
    if (issue) return setError({ message: issue, retry: false });
    if (custom) runClose(entity.trim(), period);
    else openMonth(entity.trim(), period);
  };
  const submit = () => {
    const d = buildDecision(ids, marks, notes);
    setSent({ thread: outcome!.thread_id, rejected: d.rejected });
    void run("deciding", () => decideClose(outcome!.thread_id, d.approved, d.rejected)).then((o) => {
      if (!o) return;
      reset();
      focusResult();
      reload();
    });
  };

  const ready = outcome && busy !== "running" && busy !== "loading";
  const pill = outcome && t ? statusPill(outcome.status, t.blockers.length) : null;
  const tiles = t ? statusTiles(t, !!pkg, report) : [];
  const entityName = menu?.entities.find((x) => x.entity === (meta?.entity ?? entity))?.name || meta?.entity || entity;
  const gate: Gate = pkg
    ? pendingGate({ me, preparedBy: pkg.prepared_by, blockers: t?.blockers.length ?? 0, ids, marks, notes, posting: busy === "deciding" })
    : report
      ? reportGate(report)
      : busy === "running"
        ? { tone: "blue", text: "Preparing the close…" }
        : { tone: "neutral", text: "Run the close to see what needs a decision." };
  const finding = (f: Parameters<typeof FindingCard>[0]["finding"]) => <FindingCard key={f.id} finding={f} onShow={show} />;
  const railSelected = custom && !outcome ? GENERATE : (meta?.period ?? period);

  return (
    <div className="@container mx-auto w-full max-w-[1400px] px-4 pt-6 sm:px-6 @4xl:pb-10">
      <div className="flex flex-col gap-6 @4xl:grid @4xl:grid-cols-[minmax(0,1fr)_17rem] @4xl:items-start @6xl:grid-cols-[14.5rem_minmax(0,1fr)_18rem] @6xl:gap-8">
        <PeriodRail
          menu={menu}
          entity={meta?.entity ?? entity}
          selected={railSelected}
          current={meta?.period === railSelected ? pill : null}
          busy={busy === "running" || busy === "deciding"}
          onEntity={(e) => {
            setEntity(e);
            setParams({});
          }}
          onPick={(p) => openMonth(meta?.entity ?? entity, p)}
          onGenerate={() => {
            setCustom(true);
            setParams({});
          }}
        />

        <div className="min-w-0 space-y-7">
          <CloseNotices busy={busy} status={pill ? `Status: ${pill.label}` : undefined} notFound={notFound} error={error} onRetry={retry} preparing={custom ? undefined : `the ${labelFor(undefined, period)} close`} />

          {!outcome && !busy && <CloseStartForm menu={menu} entity={entity} period={period} custom={custom} busy={busy} setEntity={setEntity} setPeriod={setPeriod} onSubmit={start} />}

          {ready && meta && pill && (
            <CloseHeader
              entityName={entityName}
              period={periodLabel(meta.period)}
              pill={pill}
              preparedBy={pkg?.prepared_by ?? report?.entries[0]?.prepared_by}
              decidedBy={report?.decided_by}
              books={meta.books_source}
              tiles={tiles}
              onJump={jump}
              onHow={engineering ? () => setHow(true) : undefined}
              howRef={howButton}
            />
          )}

          {ready && report && <CloseResult report={report} banner={resultBanner(report)} accounts={accounts} rejected={sent?.thread === outcome?.thread_id ? sent?.rejected : undefined} bannerRef={banner} onShow={show} />}

          {ready && t && (
            <>
              {t.blockers.length > 0 && (
                <Section id={SECTION_ID.blockers} title="Blocking issues" count={t.blockers.length} empty="" lead="The close cannot finish until a person resolves these.">
                  <ul className={`${LIST} border-bad/40 bg-surface shadow-card`}>{t.blockers.map(finding)}</ul>
                </Section>
              )}
              {pkg && <YearEndNote pkg={pkg} />}
              <Section id={SECTION_ID.entries} title={pkg ? "Entries to approve" : "Entries"} count={t.entries.length} empty={pkg ? "No entries were drafted. The books reconcile as they are." : "No entries were drafted."} lead={pkg && t.entries.length ? "Each entry posts only if it is approved. Open one to see its journal lines and source." : undefined}>
                <ol className="space-y-3">
                  {t.entries.map((e, i) => (
                    <CloseEntryCard
                      key={e.id}
                      entry={e}
                      index={i}
                      open={pkg ? i === current : true}
                      deciding={!!pkg}
                      active={i === current}
                      state={pkg ? entryState(e.id, seen, marks, notes) : postedState(report, e.id)}
                      findings={view?.findings ?? []}
                      accounts={accounts}
                      mark={marks[e.id]}
                      note={notes[e.id] ?? ""}
                      noteSaved={isDecided(e.id, marks, notes)}
                      canAct={canAct}
                      viewOnly={!!blockedBy}
                      lock={busy ? "common.busy" : null}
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
                {pkg && <EntriesOverview pkg={pkg} />}
              </Section>
              {meta && <PostedEarlier entries={meta.posted_earlier} accounts={accounts} onShow={show} />}
              <Section id={SECTION_ID.people} title="Needs review" count={t.people.length} empty="Nothing needs review." lead={t.people.length ? "Review these items; they do not prevent entry approval." : undefined}>
                <ul className={`${LIST} bg-surface shadow-card`}>{t.people.map(finding)}</ul>
              </Section>
              <Section title="Variance explanations" count={t.explanations.length} empty="No change from last month needed an explanation." lead={t.explanations.length ? "Written from the ledger and policy, checked against the books. Numbered chips open each source." : undefined}>
                <ul className="space-y-3">{t.explanations.map((c) => <ExplanationCard key={c.account} commentary={c} accounts={accounts} onShow={show} />)}</ul>
              </Section>
              {pkg && <ReviewExtras pkg={pkg} onShow={show} />}
              <Section id={SECTION_ID.timing} title="Timing items" count={t.timing.length} folded={totalText(t.timing.map((f) => f.amount_cents))} empty="No timing items." lead={t.timing.length ? "For information: these clear on their own next month. No entry is needed." : undefined}>
                <ul className={`${LIST} bg-surface-muted/40`}>{t.timing.map(finding)}</ul>
              </Section>
            </>
          )}
        </div>

        <GateRail
          idle={!outcome && !busy}
          tiles={tiles}
          gate={gate}
          pending={
            pkg && ready
              ? {
                  counts: decisionCounts(ids, marks, notes),
                  locked: !!blockedBy,
                  canAct,
                  allOpened: allOpened(ids, seen),
                  unopened: ids.filter((id) => !seen.has(id)).length,
                  busy: busy === "deciding",
                  ready: canSubmit(ids, marks, notes),
                  empty: ids.length === 0,
                }
              : null
          }
          onJump={jump}
          onApproveRest={() => {
            setMarks(approveRemaining(ids, marks, notes));
            focusSubmit();
          }}
          onSubmit={submit}
          onRunAgain={ready && report && report.status !== "closed" ? () => runClose(report.entity, report.period) : undefined}
          switchTo={APPROVER && me !== APPROVER ? { name: personName(APPROVER), run: () => void switchPersona(APPROVER).catch((e) => setError({ message: errorMessage(e), retry: false })) } : null}
        />
      </div>

      {source && <SourcePanel source={source} onClose={closePanel} />}
      {how && outcome && <CloseEngineeringDrawer outcome={outcome} onClose={closeHow} />}
    </div>
  );
}
