// The "Look here first" button on a model-ranked item. It only asks to open the reasons; the page owns the source panel.
import { ControlHint } from "@/components/Hint";
import Icon from "@/components/Icon";
import type { Source } from "@/lib/closeSources";
import { attentionSource } from "@/lib/closeSources";
import type { Attention } from "@/lib/schemas";
import { FOCUS } from "./styles";

export default function LookChip({ title, attention, onShow }: { title: string; attention?: Attention; onShow: (s: Source, el: HTMLElement) => void }) {
  if (!attention) return null;
  return (
    <ControlHint k="look.first"><button onClick={(e) => onShow(attentionSource(title, attention), e.currentTarget)} className={`inline-flex items-center gap-1 rounded-full bg-info-soft px-2 py-0.5 text-xs font-medium text-info ring-1 ring-inset ring-info/25 hover:ring-info/50 ${FOCUS}`}>
      <Icon name="info" className="h-3 w-3" />
      Look here first
    </button></ControlHint>
  );
}
