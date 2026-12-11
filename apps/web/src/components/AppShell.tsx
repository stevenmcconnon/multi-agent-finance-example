// The frame around every page: the dark header (product name, primary navigation, demo person switcher, engineering
// view switch, account menu) and a full-width main area; each page sets its own width. It also owns the session
// events: `hr-persona` refreshes who is signed in, `hr-expired` (any 401) sends the browser to sign-in, saying why.
import { Link, useLocation, useNavigate } from "react-router-dom";
import { useEffect, useState, type ReactNode } from "react";
import { AUTH_MODE, PERSONAS, clearToken, errorMessage, getConfig, getMe, getToken, switchPersona } from "@/lib/api";
import { useEngineering } from "@/lib/engineering";
import type { HintKey } from "@/lib/hints";
import { SESSION_EXPIRED, modelsLabel } from "@/lib/present";
import type { Config, Principal } from "@/lib/schemas";
import AccountMenu from "./AccountMenu";
import { Mark, PRODUCT } from "./Brand";
import EngineeringSwitch from "./EngineeringSwitch";
import { ControlHint, TermHint } from "./Hint";
import Icon, { type IconName } from "./Icon";
import PersonaBar from "./PersonaBar";

const NAV: { href: string; label: string; icon: IconName; hint: HintKey }[] = [
  { href: "/home", label: "Home", icon: "home", hint: "nav.home" },
  { href: "/close", label: "Close", icon: "ledger", hint: "nav.close" },
  { href: "/chat", label: "Ask", icon: "chat", hint: "nav.chat" },
  { href: "/documents", label: "Documents", icon: "docs", hint: "nav.documents" },
];

function ModelsChip({ config }: { config: Config }) {
  // In production: Planner, Writer and Judge call Claude on Amazon Bedrock.
  // In this demo: a deterministic stand-in by default, because the local stack runs without cloud credentials.
  const { live, text } = modelsLabel(config.model_backend, config.models);
  const k: HintKey = !live ? "nav.modelsStub" : config.model_backend === "bedrock" ? "nav.modelsBedrock" : "nav.modelsLive";
  return (
    <TermHint k={k} extra={live ? undefined : "Run `make up-bedrock` to use Claude."}>
      <span className="inline-flex items-center gap-1.5 rounded-full bg-violet-500/15 px-2 py-0.5 font-mono text-xs text-violet-600 ring-1 ring-violet-500/30 dark:text-violet-300 lg:bg-white/10 lg:text-ink-text lg:ring-white/15">
        <span className={`h-1.5 w-1.5 rounded-full ${live ? "bg-good" : "bg-warn"}`} />
        models: {text}
      </span>
    </TermHint>
  );
}

export default function AppShell({ children }: { children: ReactNode }) {
  const [me, setMe] = useState<Principal | null>(null);
  const [switchError, setSwitchError] = useState<string | null>(null);
  const [config, setConfig] = useState<Config | null>(null);
  const engineering = useEngineering();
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

  const role = me ? (PERSONAS.find((p) => p.user === me.user_id)?.role ?? me.roles.join(", ")) : "";
  const models = config && <ModelsChip config={config} />;
  const nav = (phone: boolean) =>
    NAV.map((n) => {
      const current = pathname.startsWith(n.href);
      return (
        <ControlHint key={n.href} k={n.hint}><Link
          to={n.href}
          aria-current={current ? "page" : undefined}
          className={
            phone
              ? `flex-1 border-b-2 py-2 text-center text-sm font-medium ${current ? "border-accent text-ink-text" : "border-transparent text-ink-text/65"}`
              : `flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-sm font-medium ${current ? "bg-white/12 text-ink-text" : "text-ink-text/70 hover:bg-white/5 hover:text-ink-text"}`
          }
        >
          {!phone && <Icon name={n.icon} className="h-4 w-4 opacity-80" />}
          {n.label}
        </Link></ControlHint>
      );
    });

  return (
    <>
      <header className="sticky top-0 z-30 border-b-2 border-accent bg-ink text-ink-text">
        <div className="flex h-14 items-center gap-3 px-3 sm:px-5">
          <Link to={me ? "/home" : "/"} className="flex items-center gap-2 rounded-lg pr-2 font-semibold tracking-tight">
            <Mark />
            <span>{PRODUCT}</span>
          </Link>
          {me && <nav aria-label="Primary" className="hidden items-center gap-1 md:flex">{nav(false)}</nav>}
          <div className="ml-auto flex items-center gap-2 sm:gap-3">
            {me && engineering && <span className="hidden lg:inline-flex">{models}</span>}
            {me && AUTH_MODE === "local" && <span className="hidden xl:block"><PersonaBar current={me.user_id} onSwitch={switchTo} /></span>}
            {me && <EngineeringSwitch />}
            {me && <AccountMenu me={me} role={role} models={models} switchError={switchError} onSwitch={switchTo} onSignOut={signOut} />}
          </div>
        </div>
        {me && <nav aria-label="Primary" className="flex px-2 md:hidden">{nav(true)}</nav>}
      </header>
      <main className="flex w-full flex-1 flex-col">{children}</main>
    </>
  );
}
