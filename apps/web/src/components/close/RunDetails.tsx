// The collapsed "Run details" block: agent release and a trace id with a copy button. Copy status is local; nothing is sent anywhere.
import { useState } from "react";
import { ControlHint, TermHint, TERM } from "@/components/Hint";
import { FOCUS } from "./styles";

export default function RunDetails({ release, traceId }: { release?: string | null; traceId?: string | null }) {
  const [copied, setCopied] = useState("");
  const copy = (text: string) => navigator.clipboard.writeText(text).then(() => setCopied("Copied"), () => setCopied("Could not copy; select the id and copy it by hand"));
  return (
    <details className="rounded border border-neutral-200 bg-white text-sm dark:border-neutral-800 dark:bg-neutral-900">
      <summary className={`cursor-pointer rounded p-3 font-medium ${FOCUS}`}>Run details</summary>
      <dl className="space-y-2 p-3 pt-0">
        {release && (
          <div>
            <dt className="text-neutral-600 dark:text-neutral-400"><TermHint k="runDetails.release" className={TERM}>Agent and release</TermHint></dt>
            <dd className="break-words">{release}</dd>
          </div>
        )}
        {traceId && (
          <div>
            <dt className="text-neutral-600 dark:text-neutral-400"><TermHint k="runDetails.trace" className={TERM}>Trace id</TermHint></dt>
            <dd className="flex flex-wrap items-center gap-2">
              <span className="break-all font-mono">{traceId}</span>
              <ControlHint k="runDetails.copy"><button onClick={() => void copy(traceId)} className={`rounded border border-neutral-400 px-2 py-0.5 text-xs ${FOCUS}`}>Copy</button></ControlHint>
              <span role="status" className="text-xs text-neutral-600 dark:text-neutral-400">{copied}</span>
            </dd>
          </div>
        )}
      </dl>
    </details>
  );
}
