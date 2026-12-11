import { describe, expect, it, vi } from "vitest";
import { Commentary } from "@/lib/schemas";
import { click, mount } from "@/test/mount";
import ExplanationCard from "./ExplanationCard";

const TEXT =
  "Software expense rose to $8,100.00 in 2026-11 from $5,000.00 the prior month, a change of +$3,100.00 (62.0%) [1]. The November total includes three postings:\n- $4,400.00 for Cloudhost hosting for November [2].\n- $3,600.00 for the Draftline annual design license, covering 2026-11-01 to 2027-10-31 (12 months) [3].\n- $100.00 for Domain renewals [4].\n\nThe prepaid expense policy requires that a payment of $1,000.00 or more that covers more than one month be recorded as a prepaid expense [5].";
/** What a reader sees: the text without the hidden hint sentences the hint wrappers carry for screen readers. */
const visible = (el: Element) => {
  const c = el.cloneNode(true) as Element;
  c.querySelectorAll("[hidden]").forEach((h) => h.remove());
  return c.textContent ?? "";
};
const citation = (n: number) => ({ document_id: `00000000-0000-4000-8000-00000000000${n}`, title: `Source ${n}`, uri: `ledger://acme-us/2026-11/${n}`, snippet: `snippet ${n}` });

describe("a variance explanation", () => {
  it("renders paragraphs and a real bullet list, with each [n] marker as a numbered chip that opens its source", () => {
    const onShow = vi.fn();
    const c = Commentary.parse({ account: "6100", text: TEXT, grounded: true, citations: [1, 2, 3, 4, 5].map(citation) });
    const box = mount(<ul><ExplanationCard commentary={c} accounts={{ "6100": "Software expense" }} onShow={onShow} /></ul>);

    const paragraphs = [...box.querySelectorAll("p")].map(visible);
    expect(paragraphs.some((t) => t.startsWith("Software expense rose to $8,100.00") && t.endsWith("The November total includes three postings:"))).toBe(true);
    expect(paragraphs.some((t) => t.startsWith("The prepaid expense policy requires"))).toBe(true);
    const items = [...box.querySelectorAll("li li")].map(visible);
    expect(items).toEqual([
      "$4,400.00 for Cloudhost hosting for November2.",
      "$3,600.00 for the Draftline annual design license, covering 2026-11-01 to 2027-10-31 (12 months)3.",
      "$100.00 for Domain renewals4.",
    ]);
    expect(visible(box)).not.toMatch(/\. -|\[\d\]/); // no ". -" fragments and no raw markers left

    const markers = [...box.querySelectorAll("button[aria-label^='Open source']")];
    expect(markers.map((b) => b.getAttribute("aria-label"))).toEqual([1, 2, 3, 4, 5].map((n) => `Open source ${n}`));
    click(markers[2]);
    expect(onShow).toHaveBeenCalledWith(expect.objectContaining({ title: "Source [3] for 6100 Software expense", first: 3 }), markers[2]);
  });

  it("shows a withheld explanation as needing a person, never its text", () => {
    const c = Commentary.parse({ account: "6100", text: TEXT, grounded: false });
    const box = mount(<ul><ExplanationCard commentary={c} accounts={{}} onShow={() => {}} /></ul>);
    expect(box.textContent).toContain("Needs a person to explain.");
    expect(box.textContent).not.toContain("Cloudhost");
  });
});
