// A short plain-words explanation, text from lib/hints.ts. It does not hold app state or move layout. Pick the wrapper by what the child is:
//
//   wrapper        child                          wrapper focusable?  child cloned?          opens on
//   TermHint       plain words or a badge         yes (tab stop)      no                     hover, focus, tap
//   PassiveHint    text inside a button/summary   no (the control is) no                     hover, tap
//   ControlHint    an enabled button, link, input no (the child is)   aria-describedby added  hover, focus
//   ControlHint    the same, `disabled` set       yes (tab stop)      pointer-events-none    hover, focus, tap
//
// A disabled control gets no events of its own, so its wrapper takes focus and the tap instead.
import { cloneElement, isValidElement, useCallback, useEffect, useId, useLayoutEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { HINTS, type HintKey } from "@/lib/hints";
import { placeTip } from "@/lib/hintPlace";

/** Dashed, not dotted: a dotted underline in this app means "opens the record behind this figure". */
export const TERM = "cursor-help underline decoration-dashed decoration-neutral-400 underline-offset-2";
const RING = "rounded focus-visible:outline-2 focus-visible:outline-blue-600";

type Props = {
  /** The hint to show; null shows nothing (and keeps the same elements, so focus is never lost when it changes). */
  k: HintKey | null;
  extra?: string;
  /** Which row of the table above: set by the exported wrappers, never by a call site. */
  variant: "term" | "passive" | "control" | "disabled";
  className?: string;
  children: React.ReactNode;
};

function Hint({ k, extra, variant, className = "", children }: Props) {
  const id = useId();
  const box = useRef<HTMLSpanElement>(null);
  const tip = useRef<HTMLDivElement>(null);
  const [on, setOn] = useState({ hover: false, focus: false, tap: false, dismissed: false });
  const [host, setHost] = useState<Element | null>(null);
  const [pos, setPos] = useState<{ left: number; top: number } | null>(null);
  const text = k ? HINTS[k] + (extra ? ` ${extra}` : "") : "";
  const open = !!text && !on.dismissed && (on.hover || on.focus || on.tap);
  const wrapped = variant === "control"; // a display:contents wrapper: the child keeps its own layout
  const disabled = variant === "disabled";
  const set = (p: Partial<typeof on>) => setOn((o) => ({ ...o, ...p }));

  useLayoutEffect(() => setHost(open ? box.current?.closest("dialog") ?? document.body : null), [open]); // a modal dialog covers the page: its hints must live inside it
  const measure = useCallback(() => {
    if (!box.current || !tip.current) return;
    const a = (wrapped ? box.current.firstElementChild ?? box.current : box.current).getBoundingClientRect();
    const t = tip.current.getBoundingClientRect();
    setPos(placeTip(a, { w: t.width, h: t.height }, window.innerWidth, window.innerHeight));
  }, [wrapped]);
  useLayoutEffect(() => void (open && host && measure()), [open, host, text, measure]); // set before paint, so a stale position never shows

  useEffect(() => {
    if (!open) return;
    const key = (e: KeyboardEvent) => e.key === "Escape" && set({ dismissed: true });
    const away = (e: PointerEvent) => !box.current?.contains(e.target as Node) && set({ hover: false, tap: false });
    document.addEventListener("keydown", key);
    document.addEventListener("pointerdown", away);
    // a focus that scrolls the page, or a resize, moves the trigger: follow it instead of closing
    window.addEventListener("scroll", measure, true);
    window.addEventListener("resize", measure);
    return () => {
      document.removeEventListener("keydown", key);
      document.removeEventListener("pointerdown", away);
      window.removeEventListener("scroll", measure, true);
      window.removeEventListener("resize", measure);
    };
  }, [open, measure]);

  const child = wrapped && text && isValidElement<Record<string, unknown>>(children) ? cloneElement(children, { "aria-describedby": id }) : children;
  const inert = disabled && isValidElement<{ className?: string }>(child) ? cloneElement(child, { className: `${child.props.className ?? ""} pointer-events-none` }) : child;
  const focusable = (variant === "term" || disabled) && !!text;
  return (
    <span
      ref={box}
      tabIndex={focusable ? 0 : undefined}
      aria-describedby={focusable ? id : undefined}
      onMouseEnter={() => set({ hover: true, dismissed: false })}
      onMouseLeave={() => set({ hover: false, tap: false })}
      onFocus={(e) => e.target.matches(":focus-visible") && set({ focus: true, dismissed: false })}
      onBlur={() => set({ focus: false })}
      onClick={() => !wrapped && set({ tap: true, dismissed: false })}
      className={`${wrapped ? "contents" : "inline-block max-w-full"} ${focusable ? RING : ""} ${className}`}
    >
      {inert}
      {text && <span id={id} hidden>{text}</span>}
      {open && host &&
        createPortal(
          <div
            ref={tip}
            aria-hidden
            style={{ left: pos?.left ?? 0, top: pos?.top ?? 0, visibility: pos ? "visible" : "hidden" }}
            className="pointer-events-none fixed z-50 w-72 max-w-[calc(100vw-1rem)] break-words rounded-lg bg-neutral-950 px-3 py-2 text-left text-xs font-normal normal-case leading-relaxed tracking-normal text-white shadow-xl dark:bg-white dark:text-neutral-950"
          >
            {text}
          </div>,
          host,
        )}
    </span>
  );
}

type Wrapper = Omit<Props, "variant">;
export const TermHint = (p: Wrapper) => <Hint variant="term" {...p} />;
export const PassiveHint = (p: Wrapper) => <Hint variant="passive" {...p} />;
export const ControlHint = ({ disabled, ...p }: Wrapper & { disabled?: boolean }) => <Hint variant={disabled ? "disabled" : "control"} {...p} />;
