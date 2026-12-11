import { Link, useLocation, useNavigate } from "react-router-dom";
import { useEffect, useState } from "react";
import { ControlHint, TermHint, TERM } from "@/components/Hint";
import type { HintKey } from "@/lib/hints";
import { AUTH_MODE, PERSONAS, clearToken, errorMessage, getConfig, getMe, getToken, switchPersona } from "@/lib/api";
import { SESSION_EXPIRED, modelName } from "@/lib/present";
import type { Config, Principal } from "@/lib/schemas";

export default function Nav() {
  const [me, setMe] = useState<Principal | null>(null);
  const [switchError, setSwitchError] = useState<string | null>(null);
  const [config, setConfig] = useState<Config | null>(null);
  const { pathname } = useLocation();
  const navigate = useNavigate();

  useEffect(() => {
    if (getToken()) getMe().then(setMe, () => setMe(null));
  }, [pathname]);

  useEffect(() => {
    const refresh = () => getMe().then(setMe, () => setMe(null));
    // any 401 (lib/api.ts already dropped the token): back to sign-in, saying why
    const expired = () => {
      setMe(null);
      navigate("/", { replace: true, state: { notice: SESSION_EXPIRED } });
    };
    window.addEventListener("hr-persona", refresh);
    window.addEventListener("hr-expired", expired);
    getConfig().then(setConfig);
    return () => {
      window.removeEventListener("hr-persona", refresh);
      window.removeEventListener("hr-expired", expired);
    };
  }, [navigate]);

  const switchTo = async (user: (typeof PERSONAS)[number]["user"]) => {
    setSwitchError(null);
    try {
      await switchPersona(user);
    } catch (e) {
      setSwitchError(errorMessage(e));
    }
  };

  const signOut = () => {
    clearToken();
    setMe(null);
    navigate("/");
  };

  const link = (href: string, label: string, k: HintKey) => (
    <ControlHint k={k}><Link
      to={href}
      className={`rounded px-2 py-1 hover:bg-neutral-200 dark:hover:bg-neutral-800 ${
        pathname.startsWith(href) ? "font-semibold text-neutral-900 dark:text-white" : "text-neutral-600 dark:text-neutral-400"
      }`}
    >
      {label}
    </Link></ControlHint>
  );

  return (
    <header className="border-b border-neutral-200 bg-white dark:border-neutral-800 dark:bg-neutral-900">
      <div className="mx-auto flex max-w-5xl flex-wrap items-center gap-2 px-4 py-2 text-sm">
        <Link to="/" className="mr-2 font-semibold tracking-tight">
          Multi-Agent RAG Finance Assistant
        </Link>
        {me && link("/chat", "Chat", "nav.chat")}
        {me && link("/close", "Close", "nav.close")}
        {me && link("/documents", "Documents", "nav.documents")}
        <span className="ml-auto flex flex-wrap items-center gap-2 text-neutral-600 dark:text-neutral-400">
          {me ? (
            <>
              <span>
                <TermHint k="nav.user" className={TERM}><span className="font-medium text-neutral-900 dark:text-neutral-100">{me.user_id}</span></TermHint>
                <TermHint k="nav.org" className="mx-1">@{me.org_slug}</TermHint>
              </span>
              {me.roles.map((r) => (
                <TermHint key={r} k="nav.role"><span className="rounded bg-blue-100 px-1.5 py-0.5 text-xs text-blue-800 dark:bg-blue-900/50 dark:text-blue-200">
                  {r}
                </span></TermHint>
              ))}
              {me.groups.map((g) => (
                <TermHint key={g} k="nav.group"><span className="rounded bg-neutral-200 px-1.5 py-0.5 text-xs dark:bg-neutral-800">
                  {g}
                </span></TermHint>
              ))}
              {AUTH_MODE === "local" && (
                // In production: one person, one sign-in (Cognito). In this demo: a persona switcher, because the point
                // of the demo is to show the same question under different permissions.
                <ControlHint k="nav.persona"><select
                  aria-label="Switch persona"
                  value={me.user_id}
                  onChange={(e) => switchTo(e.target.value as (typeof PERSONAS)[number]["user"])}
                  className="rounded border border-neutral-300 bg-white px-1 py-0.5 text-xs dark:border-neutral-700 dark:bg-neutral-900"
                >
                  {PERSONAS.map((p) => (
                    <option key={p.user} value={p.user} title={p.desc}>
                      {p.user} ({p.role})
                    </option>
                  ))}
                </select></ControlHint>
              )}
              {config &&
                // In production: Planner, Writer and Judge call Claude on Amazon Bedrock.
                // In this demo: a deterministic stand-in by default, because the local stack runs without cloud credentials.
                (config.model_backend === "bedrock" ? (
                  <TermHint k="nav.modelsBedrock" extra={`Generate: ${modelName(config.models.generate ?? "")}. Verify: ${modelName(config.models.verify ?? "")}.`}><span
                    className="rounded-full bg-violet-100 px-2 py-0.5 text-xs font-medium text-violet-800 dark:bg-violet-900/60 dark:text-violet-200"
                  >
                    Models: Claude on Amazon Bedrock
                  </span></TermHint>
                ) : (
                  <TermHint k="nav.modelsStub" extra="Run `make up-bedrock` to use Claude."><span
                    className="rounded-full bg-neutral-200 px-2 py-0.5 text-xs font-medium text-neutral-700 dark:bg-neutral-800 dark:text-neutral-300"
                  >
                    Models: offline stub
                  </span></TermHint>
                ))}
              {switchError && <span className="text-xs text-red-700 dark:text-red-300">{switchError}</span>}
              <ControlHint k="nav.signOut"><button onClick={signOut} className="underline hover:text-neutral-900 dark:hover:text-white">
                Sign out
              </button></ControlHint>
            </>
          ) : (
            <span>Not signed in</span>
          )}
        </span>
      </div>
    </header>
  );
}
