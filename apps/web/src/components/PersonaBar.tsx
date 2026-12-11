// Demo only: the one-click person switcher in the header ("Viewing as alice | bob | carol"). The page reacts to the
// `hr-persona` event that switchPersona (lib/api.ts) sends; this owns no state of its own.
import { PERSONAS } from "@/lib/api";
import { PERSONA_CAN, displayName } from "@/lib/present";
import { ControlHint } from "./Hint";

type Persona = (typeof PERSONAS)[number]["user"];

export default function PersonaBar({ current, onSwitch }: { current: string; onSwitch: (user: Persona) => void }) {
  return (
    <div role="group" aria-label="Switch person (demo)" className="flex items-center gap-1 rounded-full bg-white/5 p-0.5 text-xs ring-1 ring-white/10">
      <span className="px-2 text-ink-text/60">Viewing as</span>
      {PERSONAS.map((p) => (
        <ControlHint key={p.user} k="nav.persona" extra={`${PERSONA_CAN[p.user].does}. ${PERSONA_CAN[p.user].reads}.`}>
          <button
            type="button"
            aria-pressed={p.user === current}
            onClick={() => p.user !== current && onSwitch(p.user)}
            className={`rounded-full px-2.5 py-1 font-medium ${p.user === current ? "bg-white text-ink" : "text-ink-text/80 hover:bg-white/10 hover:text-ink-text"}`}
          >
            {displayName(p.user)}
          </button>
        </ControlHint>
      ))}
    </div>
  );
}
