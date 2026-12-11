// Test helper: mounts a React tree in the happy-dom document and cleans it up. It is not part of the app bundle.
import { act, type ReactNode } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach } from "vitest";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
const open: { root: Root; box: HTMLElement }[] = [];
afterEach(() => {
  for (const { root, box } of open.splice(0)) {
    act(() => root.unmount());
    box.remove();
  }
});

export function mount(ui: ReactNode) {
  const box = document.body.appendChild(document.createElement("div"));
  const root = createRoot(box);
  open.push({ root, box });
  act(() => root.render(ui));
  return box;
}
/** Runs `fn` inside act, then lets already-resolved promises settle. */
export const flush = async (fn: () => unknown = () => {}) => {
  await act(async () => {
    await fn();
    await Promise.resolve();
  });
};
export const click = (el: Element) => act(() => void el.dispatchEvent(new MouseEvent("click", { bubbles: true })));
