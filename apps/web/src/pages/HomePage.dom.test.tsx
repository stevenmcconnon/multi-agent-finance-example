import { MemoryRouter } from "react-router-dom";
import { describe, expect, it, vi } from "vitest";
import * as api from "@/lib/api";
import { EXAMPLES } from "@/lib/examples";
import { flush, mount } from "@/test/mount";
import HomePage from "./HomePage";

vi.mock("@/lib/api", async (orig) => ({
  ...(await orig<typeof api>()),
  getToken: () => "token",
  getConfig: async () => null,
  getMe: async () => ({ user_id: "alice", org_id: "", org_slug: "acme", groups: [], roles: ["analyst"] }),
}));

describe("the home page", () => {
  it("links each card to the screen it names, and each link says what it does", async () => {
    const box = mount(<MemoryRouter><HomePage /></MemoryRouter>);
    await flush();
    const card = (title: string) => [...box.querySelectorAll("a")].find((a) => a.textContent?.includes(title));
    const href = (title: string) => card(title)?.getAttribute("href");
    expect(href("Review November's close")).toBe("/close?entity=acme-us&period=2026-11");
    expect(href("Close the fiscal year")).toBe("/close?entity=acme-us&period=2026-12");
    expect(href("A clean month")).toBe("/close?entity=acme-us&period=2026-08");
    expect(href("Ask about a filing")).toBe(`/chat?q=${encodeURIComponent(EXAMPLES[0].q)}`);
    expect(href("Your documents")).toBe("/documents");
    const actions = { "Review November's close": "Review close", "Close the fiscal year": "Start year-end", "A clean month": "View clean close", "Ask about a filing": "Ask this question", "Your documents": "Browse documents" };
    for (const [title, action] of Object.entries(actions)) expect(card(title)?.textContent).toContain(action);
    expect(card("Review November's close")?.textContent).toContain("Start here"); // the one recommended starting point
    expect(box.textContent).toContain("Alice");
  });
});
