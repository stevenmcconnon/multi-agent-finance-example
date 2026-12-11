// Sign-in: what the product is in one line, then the three demo people as clear choices (local mode) or the Amazon
// Cognito sign-in button. Shows why the person landed here when a session expired (the shell passes the notice).
import { useLocation, useNavigate } from "react-router-dom";
import { useState } from "react";
import { Mark, PRODUCT } from "@/components/Brand";
import { TermHint, TERM } from "@/components/Hint";
import Icon from "@/components/Icon";
import { AUTH_MODE, PERSONAS, devToken, errorMessage, setToken } from "@/lib/api";
import { startLogin } from "@/lib/auth";
import { PERSONA_CAN, displayName } from "@/lib/present";

const POINTS = [
  { icon: "ledger", text: "Prepares the month-end close and drafts the entries; a different person approves them." },
  { icon: "shield", text: "Answers only from documents each person may read, and names every source." },
  { icon: "check", text: "Checks every answer against its sources before anyone sees it." },
] as const;

export default function LoginPage() {
  const navigate = useNavigate();
  const notice = (useLocation().state as { notice?: string } | null)?.notice; // set by the shell on a 401
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState<string | null>(null);

  const pick = async (user: (typeof PERSONAS)[number]["user"]) => {
    setBusy(user);
    setError(null);
    try {
      setToken(await devToken(user));
      navigate("/home");
    } catch (e) {
      setError(errorMessage(e));
      setBusy(null);
    }
  };

  return (
    <div className="mx-auto grid w-full max-w-5xl flex-1 items-center gap-10 px-4 py-10 sm:px-6 lg:grid-cols-[1fr_26rem] lg:py-16">
      <div>
        <div className="flex items-center gap-3">
          <Mark className="h-10 w-10" />
          <span className="text-xl font-semibold tracking-tight">{PRODUCT}</span>
        </div>
        <h1 className="mt-6 text-3xl font-semibold tracking-tight sm:text-4xl">The finance team’s agent workspace.</h1>
        <p className="mt-3 max-w-xl text-lg text-fg-muted">Close the books and answer questions about company filings with a team of agents that cite their work and wait for your approval.</p>
        <ul className="mt-8 hidden space-y-3 sm:block">
          {POINTS.map((p) => (
            <li key={p.text} className="flex items-start gap-3">
              <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-accent-soft text-accent"><Icon name={p.icon} /></span>
              <span className="pt-1 text-fg-muted">{p.text}</span>
            </li>
          ))}
        </ul>
      </div>

      <div className="rounded-card border border-rule bg-surface p-6 shadow-pop">
        <h2 className="text-lg font-semibold">Sign in</h2>
        {notice && !error && <p role="status" className="mt-3 flex gap-2 rounded-lg border border-info/25 bg-info-soft p-3 text-sm"><Icon name="info" className="mt-0.5 h-4 w-4 text-info" />{notice}</p>}
        {AUTH_MODE === "local" ? (
          <>
            <p className="mt-1 text-sm text-fg-muted">
              <TermHint k="login.dev" className={TERM}>Choose a demo person</TermHint>. Each one sees and may do different things.
            </p>
            <div className="mt-4 space-y-2">
              {PERSONAS.map((p) => (
                <button
                  key={p.user}
                  type="button"
                  disabled={busy !== null}
                  onClick={() => pick(p.user)}
                  className="group flex w-full items-center gap-3 rounded-card border border-rule bg-surface p-3 text-left transition hover:border-accent disabled:opacity-60"
                >
                  <span aria-hidden className="flex h-10 w-10 shrink-0 items-center justify-center rounded-full bg-accent-soft font-semibold text-accent">{p.user.charAt(0).toUpperCase()}</span>
                  <span className="min-w-0 flex-1">
                    <span className="block font-semibold">
                      {displayName(p.user)} <span className="font-normal text-fg-muted">· {p.role}</span>
                    </span>
                    <span className="block text-sm">{PERSONA_CAN[p.user].does}</span>
                    <span className="block text-xs text-fg-muted">{PERSONA_CAN[p.user].reads}</span>
                  </span>
                  {busy === p.user ? (
                    <span aria-label="Signing in" className="h-4 w-4 animate-spin rounded-full border-2 border-accent/25 border-t-accent" />
                  ) : (
                    <Icon name="arrow" className="h-4 w-4 text-fg-muted transition-transform group-hover:translate-x-0.5 group-hover:text-accent" />
                  )}
                </button>
              ))}
            </div>
          </>
        ) : (
          <button
            type="button"
            disabled={busy !== null}
            onClick={() => {
              setBusy("cognito");
              startLogin().catch((e) => {
                setError(errorMessage(e));
                setBusy(null);
              });
            }}
            className="mt-4 w-full rounded-lg bg-accent px-4 py-2.5 font-medium text-on-accent hover:opacity-90 disabled:opacity-50"
          >
            Sign in with Amazon Cognito
          </button>
        )}
        {error && <p role="alert" className="mt-3 rounded-lg border border-bad/30 bg-bad-soft p-3 text-sm text-bad">{error}</p>}
      </div>
    </div>
  );
}
