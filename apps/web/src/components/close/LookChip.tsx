// The "Look here first" button on a model-ranked item. It only asks to open the reasons; the page owns the source panel.
import { ControlHint } from "@/components/Hint";
import type { Source } from "@/lib/closeSources";
import { attentionSource } from "@/lib/closeSources";
import type { Attention } from "@/lib/schemas";
import { FOCUS } from "./styles";

export default function LookChip({ title, attention, onShow }: { title: string; attention?: Attention; onShow: (s: Source, el: HTMLElement) => void }) {
  if (!attention) return null;
  return (
    <ControlHint k="look.first"><button onClick={(e) => onShow(attentionSource(title, attention), e.currentTarget)} className={`rounded bg-sky-100 px-1.5 py-0.5 text-xs font-medium text-sky-900 dark:bg-sky-900/50 dark:text-sky-100 ${FOCUS}`}>
      Look here first
    </button></ControlHint>
  );
}
