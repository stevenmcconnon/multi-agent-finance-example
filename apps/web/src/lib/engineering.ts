// The one switch between the product view and the engineering view. Off by default: a controller sees the result;
// on, every screen also shows how the agents got there (traces, policy decisions, model names, ids, run details).
// Owns the stored flag and its subscription; it deliberately renders nothing (components/EngineeringOnly.tsx does).
import { useSyncExternalStore } from "react";

const KEY = "hr-engineering";
const listeners = new Set<() => void>();

const read = () => {
  try {
    return localStorage.getItem(KEY) === "1";
  } catch {
    return false; // private mode or no storage: the product view
  }
};

export function setEngineering(on: boolean) {
  try {
    localStorage.setItem(KEY, on ? "1" : "0");
  } catch {
    // nothing to persist to; the listeners below still update this tab
  }
  listeners.forEach((l) => l());
}

const subscribe = (l: () => void) => {
  listeners.add(l);
  window.addEventListener("storage", l); // another tab flipped it
  return () => {
    listeners.delete(l);
    window.removeEventListener("storage", l);
  };
};

export const useEngineering = () => useSyncExternalStore(subscribe, read, () => false);
