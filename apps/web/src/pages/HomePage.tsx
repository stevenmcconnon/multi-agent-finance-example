// Where everyone lands after sign-in: a greeting, one-click cards to the main jobs (review a close, close the year,
// a clean month, ask about a filing, documents), who can do what with a one-click person switch, and, in the
// engineering view, links for engineers. It loads only who is signed in and the model config.
import { Link, useNavigate } from "react-router-dom";
import { useEffect, useState } from "react";
import { ControlHint, TermHint } from "@/components/Hint";
import Icon, { type IconName } from "@/components/Icon";
import { AUTH_MODE, PERSONAS, errorMessage, getConfig, getMe, getToken, switchPersona } from "@/lib/api";
import { useEngineering } from "@/lib/engineering";
import { lastThread } from "@/lib/lastThread";
import { PERSONA_CAN, displayName, modelsLabel } from "@/lib/present";
import type { Config, Principal } from "@/lib/schemas";
import { EXAMPLES } from "@/lib/examples";

// `action` is the link's own words: what clicking does. The first card is where a demo starts.
type Card = { to: string; title: string; line: string; icon: IconName; eyebrow: string; action: string };
const CARDS: Card[] = [
  { to: "/close?entity=acme-us&period=2026-11", eyebrow: "Month-end close", title: "Review November's close", line: "Three entries to approve, a variance explanation and items to review.", icon: "ledger", action: "Review close" },
  { to: "/close?entity=acme-us&period=2026-12", eyebrow: "Year-end close", title: "Close the fiscal year", line: "December closes in two runs; the second proposes the closing entry.", icon: "calendar", action: "Start year-end" },
  { to: "/close?entity=acme-us&period=2026-08", eyebrow: "Month-end close", title: "A clean month", line: "August reconciles with nothing to fix: see what a quiet close looks like.", icon: "check", action: "View clean close" },
  { to: `/chat?q=${encodeURIComponent(EXAMPLES[0].q)}`, eyebrow: "Ask", title: "Ask about a filing", line: `Runs “${EXAMPLES[0].q}” and shows the cited answer.`, icon: "chat", action: "Ask this question" },
  { to: "/documents", eyebrow: "Documents", title: "Your documents", line: "Every filing and policy your role may read.", icon: "docs", action: "Browse documents" },
];

const hour = new Date().getHours();
const greeting = hour < 12 ? "Good morning" : hour < 18 ? "Good afternoon" : "Good evening";

export default function HomePage() {
  const navigate = useNavigate();
  const engineering = useEngineering();
  const [me, setMe] = useState<Principal | null>(null);
  const [config, setConfig] = useState<Config | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!getToken()) {
      navigate("/", { replace: true });
      return;
    }
    const load = () => getMe().then(setMe, (e) => setError(errorMessage(e)));
    load();
    getConfig().then(setConfig);
    window.addEventListener("hr-persona", load);
    return () => window.removeEventListener("hr-persona", load);
  }, [navigate]);

  const switchTo = (user: (typeof PERSONAS)[number]["user"]) => {
    setError(null);
    switchPersona(user).catch((e) => setError(errorMessage(e)));
  };

  const persona = PERSONAS.find((p) => p.user === me?.user_id);
  const replay = lastThread();
  const models = config && modelsLabel(config.model_backend, config.models);

  return (
    <div className="mx-auto w-full max-w-6xl space-y-10 px-4 py-8 sm:px-6 sm:py-10">
      <div>
        <h1 className="text-2xl font-semibold tracking-tight sm:text-3xl">
          {me ? `${greeting}, ${displayName(me.user_id)}` : <span className="inline-block h-8 w-64 animate-pulse rounded bg-rule align-middle" />}
        </h1>
        <p className="mt-1 min-h-6 text-fg-muted">
          {persona && (
            <>
              Signed in as <span className="font-medium text-fg">{persona.role}</span> · {PERSONA_CAN[persona.user].does} · {PERSONA_CAN[persona.user].reads}
            </>
          )}
        </p>
      </div>

      {error && <p role="alert" className="rounded-card border border-bad/30 bg-bad-soft p-3 text-sm text-bad">{error}</p>}

      <nav aria-label="Start here" className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
        {CARDS.map((c, i) => (
          <Link
            key={c.title}
            to={c.to}
            className={`group flex flex-col rounded-card border bg-surface p-5 shadow-card transition hover:-translate-y-0.5 hover:border-accent hover:shadow-pop ${i === 0 ? "border-rule border-t-accent border-t-[3px]" : "border-rule"} ${i === 3 ? "lg:col-span-2" : ""}`}
          >
            <span className="flex items-center gap-3">
              <span className="flex h-10 w-10 items-center justify-center rounded-lg bg-accent-soft text-accent">
                <Icon name={c.icon} className="h-5 w-5" />
              </span>
              <span className="text-xs font-semibold tracking-[0.12em] text-fg-muted uppercase">{c.eyebrow}</span>
              {i === 0 && <span className="ml-auto rounded-full bg-accent-soft px-2.5 py-0.5 text-xs font-semibold text-accent">Start here</span>}
            </span>
            <span className="mt-4 text-lg font-semibold">{c.title}</span>
            <span className="mt-1 flex-1 text-sm text-fg-muted">{c.line}</span>
            <span className="mt-4 inline-flex items-center gap-1 text-sm font-medium text-accent">
              {c.action} <Icon name="arrow" className="h-4 w-4 transition-transform group-hover:translate-x-0.5" />
            </span>
          </Link>
        ))}
      </nav>

      {AUTH_MODE === "local" && (
        <section aria-labelledby="who-can" className="space-y-3">
          <div>
            <h2 id="who-can" className="font-semibold">Who can do what</h2>
            <p className="text-sm text-fg-muted">
              <TermHint k="home.duties">The person who prepares a close never approves it.</TermHint> Switch person in one click to see each view.
            </p>
          </div>
          <ul className="grid gap-3 md:grid-cols-3">
            {PERSONAS.map((p) => {
              const current = p.user === me?.user_id;
              return (
                <li key={p.user} className={`flex items-center gap-3 rounded-card border bg-surface p-4 ${current ? "border-accent" : "border-rule"}`}>
                  <span aria-hidden className="flex h-9 w-9 shrink-0 items-center justify-center rounded-full bg-surface-muted font-semibold text-fg-muted ring-1 ring-rule">{p.user.charAt(0).toUpperCase()}</span>
                  <span className="min-w-0 flex-1 text-sm">
                    <span className="block font-semibold">
                      {displayName(p.user)} <span className="font-normal text-fg-muted">· {p.role}</span>
                    </span>
                    <span className="block text-fg">{PERSONA_CAN[p.user].does}</span>
                    <span className="block text-xs text-fg-muted">{PERSONA_CAN[p.user].reads}</span>
                  </span>
                  {current ? (
                    <span className="rounded-full bg-accent-soft px-2.5 py-1 text-xs font-medium text-accent">You</span>
                  ) : (
                    <ControlHint k="nav.persona"><button type="button" onClick={() => switchTo(p.user)} className="rounded-lg border border-rule px-3 py-1.5 text-sm font-medium hover:border-accent hover:text-accent">
                      Switch
                    </button></ControlHint>
                  )}
                </li>
              );
            })}
          </ul>
        </section>
      )}

      {engineering && (
        <section aria-labelledby="for-engineers" className="rounded-card border border-dashed border-rule p-4">
          <h2 id="for-engineers" className="flex items-center gap-2 text-sm font-semibold">
            <Icon name="code" /> For engineers
          </h2>
          <ul className="mt-2 flex flex-wrap gap-x-6 gap-y-2 text-sm">
            <li>
              {replay ? (
                <ControlHint k="chat.replay"><Link to={`/threads/${replay}`} className="inline-flex items-center gap-1 font-medium text-accent hover:underline">
                  <Icon name="replay" /> Replay the last question thread
                </Link></ControlHint>
              ) : (
                <span className="text-fg-muted">No question thread yet: ask one, then replay it here.</span>
              )}
            </li>
            {models && (
              <li className="text-fg-muted">
                Models running: <span className="font-mono text-fg">{models.text}</span> ({config?.model_backend} backend)
              </li>
            )}
          </ul>
        </section>
      )}
    </div>
  );
}
