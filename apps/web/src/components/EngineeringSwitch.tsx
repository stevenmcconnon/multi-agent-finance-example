// The "Engineering view" on/off switch in the header (lib/engineering.ts holds the flag). A button with role="switch":
// Space and Enter toggle it, and aria-checked tells a screen reader its state.
import { setEngineering, useEngineering } from "@/lib/engineering";
import { ControlHint } from "./Hint";

export default function EngineeringSwitch() {
  const on = useEngineering();
  return (
    <ControlHint k="nav.engineering">
      <button
        type="button"
        role="switch"
        aria-checked={on}
        aria-label="Engineering view"
        onClick={() => setEngineering(!on)}
        className="flex items-center gap-2 rounded-full px-1.5 py-1 text-xs font-medium text-ink-text/80 hover:text-ink-text"
      >
        <span className={`relative h-5 w-9 rounded-full transition-colors ${on ? "bg-accent" : "bg-white/20"}`}>
          <span className={`absolute top-0.5 left-0.5 h-4 w-4 rounded-full bg-white shadow transition-transform ${on ? "translate-x-4" : ""}`} />
        </span>
        <span className="hidden sm:inline">Engineering view</span>
      </button>
    </ControlHint>
  );
}
