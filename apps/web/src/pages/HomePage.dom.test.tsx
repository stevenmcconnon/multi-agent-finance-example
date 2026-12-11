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
  it("links each card to the screen it names", async () => {
    const box = mount(<MemoryRouter><HomePage /></MemoryRouter>);
    await flush();
    const href = (title: string) => [...box.querySelectorAll("a")].find((a) => a.textContent?.includes(title))?.getAttribute("href");
    expect(href("Review November's close")).toBe("/close?entity=acme-us&period=2026-11");
    expect(href("Close the fiscal year")).toBe("/close?entity=acme-us&period=2026-12");
    expect(href("A clean month")).toBe("/close?entity=acme-us&period=2026-08");
    expect(href("Ask about a filing")).toBe(`/chat?q=${encodeURIComponent(EXAMPLES[0].q)}`);
    expect(href("Your documents")).toBe("/documents");
    expect(box.textContent).toContain("Alice");
  });
});
