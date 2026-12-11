import { act } from "react";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";
import * as api from "@/lib/api";
import { CloseOutcome } from "@/lib/schemas";
import { click, flush, mount } from "@/test/mount";
import ClosePage from "./ClosePage";

vi.mock("@/lib/api", async (orig) => ({ ...(await orig<typeof api>()), getToken: () => "token", getPeriods: async () => null, getMe: vi.fn(), getClose: vi.fn(), decideClose: vi.fn(), switchPersona: vi.fn() }));

const deferred = <T,>() => {
  let resolve!: (v: T) => void, reject!: (e: unknown) => void;
  const promise = new Promise<T>((res, rej) => ((resolve = res), (reject = rej)));
  return { promise, resolve, reject };
};
const earlier = { id: "e0", memo: "Accrue rent", source: "f0", lines: [], status: "posted", prepared_by: "alice" };
const base = { entity: "acme-us", period: "2026-11", entries: [], timing: [], needs_a_person: [], commentary: [], posted_earlier: [earlier] };
/** A pending package with no entries, prepared by alice. */
const pending = CloseOutcome.parse({ status: "awaiting_approval", thread_id: "t", package: { ...base, prepared_by: "alice" } });
const closed = CloseOutcome.parse({ status: "closed", thread_id: "t", report: { ...base, status: "closed", findings: [], posted: [] } });

const page = () => mount(<MemoryRouter initialEntries={["/close?thread=t"]}><ClosePage /></MemoryRouter>);
const buttons = (box: HTMLElement) => [...box.querySelectorAll("button")];
const confirm = (box: HTMLElement) => buttons(box).find((b) => b.textContent === "Confirm close with no entries");
const switchPersona = () => act(() => void window.dispatchEvent(new CustomEvent("hr-persona")));
const as = (user_id: string) => ({ user_id, org_id: "", org_slug: "", groups: [], roles: [] });

beforeEach(() => vi.resetAllMocks());

describe("a pending package with no entries", () => {
  it("lets another approver confirm it, submitting an empty decision", async () => {
    vi.mocked(api.getMe).mockResolvedValue(as("bob"));
    vi.mocked(api.getClose).mockResolvedValue(pending);
    vi.mocked(api.decideClose).mockResolvedValue(closed);
    const box = page();
    await flush();
    const button = confirm(box)!;
    expect(button.disabled).toBe(false);
    await flush(() => click(button));
    expect(api.decideClose).toHaveBeenCalledWith("t", [], {});
  });

  it("tells the preparer why they cannot decide, offers no decision button, and offers the switch to the approver", async () => {
    vi.mocked(api.getMe).mockResolvedValue(as("alice"));
    vi.mocked(api.getClose).mockResolvedValue(pending);
    vi.mocked(api.switchPersona).mockResolvedValue();
    const box = page();
    await flush();
    expect(box.textContent).toContain("Alice prepared this close, so another approver must decide.");
    expect(confirm(box)).toBeUndefined();
    const toCarol = buttons(box).find((b) => b.textContent === "Switch to Carol")!;
    await flush(() => click(toCarol));
    expect(api.switchPersona).toHaveBeenCalledWith("carol");
  });

  it("shows the entries posted earlier as history, with no approve or reject control", async () => {
    vi.mocked(api.getMe).mockResolvedValue(as("bob"));
    vi.mocked(api.getClose).mockResolvedValue(pending);
    const box = page();
    await flush();
    expect(box.textContent).toContain("Already posted");
    expect(box.textContent).toContain("Accrue rent");
    expect(box.textContent).toContain("Posted earlier");
    expect(buttons(box).filter((b) => /^(Approve|Reject)/.test(b.textContent ?? ""))).toEqual([]);
  });
});

describe("a pending package with an entry", () => {
  const withEntry = CloseOutcome.parse({ status: "awaiting_approval", thread_id: "t", package: { ...base, prepared_by: "alice", entries: [{ id: "e1", memo: "Bank fee", source: "f1", lines: [], status: "draft", prepared_by: "alice" }] } });
  const decideButtons = (box: HTMLElement) => buttons(box).filter((b) => /^(Approve|Reject)\b/.test(b.textContent ?? "") && !/remaining|first|decided/.test(b.textContent ?? ""));

  it("shows the preparer the entry with no approve or reject control at all", async () => {
    vi.mocked(api.getMe).mockResolvedValue(as("alice"));
    vi.mocked(api.getClose).mockResolvedValue(withEntry);
    const box = page();
    await flush();
    expect(box.textContent).toContain("Bank fee");
    expect(box.textContent).toContain("Source record");
    expect(decideButtons(box)).toEqual([]);
  });

  it("gives another approver approve and reject, and says why approve-all waits", async () => {
    vi.mocked(api.getMe).mockResolvedValue(as("carol"));
    vi.mocked(api.getClose).mockResolvedValue(withEntry);
    const box = page();
    await flush();
    expect(decideButtons(box).map((b) => b.textContent?.replace(/[ra]$/, "").trim())).toEqual(["Reject", "Approve"]);
    expect(buttons(box).find((b) => b.textContent === "Approve all remaining")?.disabled).toBe(false); // the one entry shows open, so it counts as opened
    expect(buttons(box).some((b) => b.textContent === "Switch to Carol")).toBe(false);
  });
  it("labels a disabled approve-all with what to do first", async () => {
    const two = CloseOutcome.parse({ ...withEntry, package: { ...withEntry.package, entries: [...withEntry.package!.entries, { ...withEntry.package!.entries[0], id: "e2", memo: "Accrue rent" }] } });
    vi.mocked(api.getMe).mockResolvedValue(as("carol"));
    vi.mocked(api.getClose).mockResolvedValue(two);
    const box = page();
    await flush();
    const all = buttons(box).find((b) => b.textContent === "Open 1 more entry first");
    expect(all?.disabled).toBe(true);
  });
});

describe("the final result", () => {
  it("shows the entries posted earlier too, with no approve or reject control", async () => {
    vi.mocked(api.getMe).mockResolvedValue(as("bob"));
    vi.mocked(api.getClose).mockResolvedValue(closed);
    const box = page();
    await flush();
    expect(box.textContent).toContain("Closed");
    expect(box.textContent).toContain("Already posted");
    expect(box.textContent).toContain("Accrue rent");
    expect(box.textContent).toContain("Posted earlier");
    expect(buttons(box).filter((b) => /^(Approve|Reject|Confirm)/.test(b.textContent ?? ""))).toEqual([]);
  });
});

describe("switching persona while a load is pending", () => {
  it("never shows the previous persona's controls, even when the package arrives before the identity", async () => {
    vi.mocked(api.getMe).mockResolvedValueOnce(as("carol"));
    vi.mocked(api.getClose).mockResolvedValueOnce(pending);
    const box = page();
    await flush();
    expect(confirm(box)?.disabled).toBe(false); // carol may decide on alice's package

    const me = deferred<ReturnType<typeof as>>();
    vi.mocked(api.getMe).mockReturnValueOnce(me.promise);
    vi.mocked(api.getClose).mockResolvedValueOnce(pending);
    switchPersona();
    await flush();
    expect(confirm(box)).toBeUndefined(); // the package is here, the identity is not: nothing to click yet
    await flush(() => me.resolve(as("alice")));
    expect(confirm(box)).toBeUndefined();
    expect(box.textContent).toContain("Alice prepared this close, so another approver must decide.");
  });

  it("ignores an older request that fails late: no error, and the newer load keeps its busy line", async () => {
    const oldMe = deferred<ReturnType<typeof as>>(), oldClose = deferred<CloseOutcome>(), newClose = deferred<CloseOutcome>();
    vi.mocked(api.getMe).mockReturnValueOnce(oldMe.promise).mockResolvedValueOnce(as("bob"));
    vi.mocked(api.getClose).mockReturnValueOnce(oldClose.promise).mockReturnValueOnce(newClose.promise);
    const box = page();
    switchPersona();
    await flush();
    await flush(() => oldClose.reject(new Error("carol's request failed")));
    expect(box.textContent).not.toContain("carol's request failed");
    expect(box.querySelector('[role="alert"]')).toBeNull();
    expect(box.textContent).toContain("Loading the close…"); // still busy: the old request did not clear it
    await flush(() => newClose.resolve(pending));
    expect(confirm(box)?.disabled).toBe(false);
    expect(box.querySelector('[role="alert"]')).toBeNull();
  });
});
