// Renders its children only in the engineering view (lib/engineering.ts). Wrap anything a controller does not need
// to do their job: agent traces, policy decisions, model names, thread ids, scorer and run details.
import type { ReactNode } from "react";
import { useEngineering } from "@/lib/engineering";

export default function EngineeringOnly({ children }: { children: ReactNode }) {
  return useEngineering() ? <>{children}</> : null;
}
