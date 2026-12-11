// The signed-in person's menu in the header: who and what role, the demo person switcher, sign out; in the
// engineering view also their groups and the running models. It owns only whether the menu is open.
import { useEffect, useRef, useState } from "react";
import { AUTH_MODE, PERSONAS } from "@/lib/api";
import { useEngineering } from "@/lib/engineering";
import { displayName } from "@/lib/present";
import type { Principal } from "@/lib/schemas";
import { ControlHint, TermHint } from "./Hint";
import Icon from "./Icon";

type Persona = (typeof PERSONAS)[number]["user"];
type Props = { me: Principal; role: string; models: React.ReactNode; switchError: string | null; onSwitch: (user: Persona) => void; onSignOut: () => void };

export default function AccountMenu({ me, role, models, switchError, onSwitch, onSignOut }: Props) {
  const [open, setOpen] = useState(false);
  const box = useRef<HTMLDivElement>(null);
  const button = useRef<HTMLButtonElement>(null);
  const engineering = useEngineering();

  useEffect(() => {
    if (!open) return;
    const key = (e: KeyboardEvent) => {
      if (e.key !== "Escape") return;
      setOpen(false);
      button.current?.focus();
    };
    const away = (e: PointerEvent) => !box.current?.contains(e.target as Node) && setOpen(false);
    document.addEventListener("keydown", key);
    document.addEventListener("pointerdown", away);
    return () => {
      document.removeEventListener("keydown", key);
      document.removeEventListener("pointerdown", away);
    };
  }, [open]);

  return (
    <div ref={box} className="relative">
      <button
        ref={button}
        type="button"
        aria-expanded={open}
        aria-haspopup="true"
        aria-label={`Account: ${displayName(me.user_id)}, ${role}`}
        onClick={() => setOpen((o) => !o)}
        className="flex items-center gap-2 rounded-full py-1 pr-2 pl-1 text-sm text-ink-text hover:bg-white/10"
      >
        <span aria-hidden className="flex h-7 w-7 items-center justify-center rounded-full bg-accent text-xs font-semibold text-on-accent">{me.user_id.charAt(0).toUpperCase()}</span>
        <span className="hidden text-left leading-tight md:block">
          <span className="block font-medium">{displayName(me.user_id)}</span>
          <span className="block text-xs text-ink-text/70">{role}</span>
        </span>
        <Icon name="chevron" className="h-4 w-4 text-ink-text/70" />
      </button>
      {open && (
        <div className="absolute right-0 z-40 mt-2 w-72 max-w-[calc(100vw-1.5rem)] overflow-hidden rounded-card border border-rule bg-surface text-fg shadow-pop">
          <div className="space-y-1 border-b border-rule px-4 py-3">
            <TermHint k="nav.user"><span className="font-semibold">{displayName(me.user_id)}</span></TermHint>
            <p className="text-sm text-fg-muted">
              <TermHint k="nav.role">{role}</TermHint> · <TermHint k="nav.org">{me.org_slug} workspace</TermHint>
            </p>
            {engineering && (
              <div className="flex flex-wrap gap-1 pt-1">
                {me.groups.length ? me.groups.map((g) => (
                  <TermHint key={g} k="nav.group"><span className="rounded-full bg-surface-muted px-2 py-0.5 font-mono text-xs text-fg-muted ring-1 ring-rule">{g}</span></TermHint>
                )) : <span className="text-xs text-fg-muted">no reader groups</span>}
              </div>
            )}
            {engineering && <div className="pt-1 lg:hidden">{models}</div>}
          </div>
          {AUTH_MODE === "local" && (
            // In production: one person, one sign-in (Cognito). In this demo: a persona switcher, because the point
            // of the demo is to show the same question under different permissions.
            <label className="block border-b border-rule px-4 py-3 text-xs font-medium text-fg-muted">
              Switch person (demo)
              <ControlHint k="nav.persona"><select
                aria-label="Switch persona"
                value={me.user_id}
                onChange={(e) => onSwitch(e.target.value as Persona)}
                className="mt-1 block w-full rounded-lg border border-rule bg-surface px-2 py-1.5 text-sm text-fg"
              >
                {PERSONAS.map((p) => (
                  <option key={p.user} value={p.user} title={p.desc}>
                    {displayName(p.user)} ({p.role})
                  </option>
                ))}
              </select></ControlHint>
              {switchError && <span className="mt-1 block text-bad">{switchError}</span>}
            </label>
          )}
          <ControlHint k="nav.signOut"><button type="button" onClick={onSignOut} className="block w-full px-4 py-2.5 text-left text-sm hover:bg-surface-muted">
            Sign out
          </button></ControlHint>
        </div>
      )}
    </div>
  );
}
