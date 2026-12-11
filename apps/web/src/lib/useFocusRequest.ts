// Returns a function that asks for focus after the next render, for targets that may not exist yet (a note box, a button that just enabled).
// It does not know what is focused: the caller passes that in.
import { useEffect, useRef, useState } from "react";

export function useFocusRequest(focus: () => void): () => void {
  const [n, setN] = useState(0);
  const latest = useRef(focus);
  useEffect(() => void (latest.current = focus));
  useEffect(() => {
    if (n) latest.current();
  }, [n]);
  return () => setN((c) => c + 1);
}
