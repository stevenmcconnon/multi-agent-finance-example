import { act } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { setEngineering } from "@/lib/engineering";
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

// Acme US, November 2026, as the API sends it: the writer quoted the July close's masked explanation as marker [2]
const MEMORY_TEXT =
  'Software expense was $8,100.00 in 2026-11 against $5,000.00 in the prior month, a change of +$3,100.00 (62.0%). [1] In an earlier close (July) a controller accepted this explanation of Software expense, figures omitted: "Software expense was [earlier figure] in [earlier date] against [earlier figure] in the prior month. [2] Software expense includes $4,400.00 posted 2026-11-15 for Cloudhost hosting for November. [3]';
const remembered = { period: "2026-07", name: "Software expense", decided_by: "carol", decided_on: "2026-12-11", text: "Software expense was [earlier figure] in [earlier date]." };

describe("an explanation that remembers an earlier close", () => {
  afterEach(() => act(() => setEngineering(false)));
  const card = () => {
    const c = Commentary.parse({ account: "6100", text: MEMORY_TEXT, grounded: true, citations: [1, 2, 3].map(citation), from_earlier_closes: [remembered] });
    return mount(<ul><ExplanationCard commentary={c} accounts={{ "6100": "Software expense" }} onShow={() => {}} /></ul>);
  };

  it("summarises it in the product view: no placeholders, no wall-clock date, and the other chips keep their numbers", () => {
    const box = card();
    const text = visible(box);
    expect(text).not.toMatch(/\[earlier (figure|date)\]|In an earlier close \(July\)|Dec 11/);
    expect(text).toContain("A similar explanation was accepted in an earlier close (July 2026). Amounts and dates are hidden.");
    expect(text).toContain("Accepted by Carol");
    expect([...box.querySelectorAll("button[aria-label^='Open source']")].map((b) => b.getAttribute("aria-label"))).toEqual(["Open source 1", "Open source 3"]);
  });

  it("shows the stored masked text, its marker and the decision date in the engineering view", () => {
    act(() => setEngineering(true));
    const text = visible(card());
    expect(text).toContain("[earlier figure]");
    expect(text).toContain("Dec 11, 2026");
  });
});
