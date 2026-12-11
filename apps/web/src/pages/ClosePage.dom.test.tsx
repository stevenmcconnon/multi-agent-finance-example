import { act } from "react";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";
import * as api from "@/lib/api";
import { CloseOutcome } from "@/lib/schemas";
import { click, flush, mount } from "@/test/mount";
import ClosePage from "./ClosePage";

vi.mock("@/lib/api", async (orig) => ({ ...(await orig<typeof api>()), getToken: () => "token", getPeriods: async () => null, getMe: vi.fn(), getClose: vi.fn(), decideClose: vi.fn() }));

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

  it("tells the preparer why they cannot decide, and offers no button", async () => {
    vi.mocked(api.getMe).mockResolvedValue(as("alice"));
    vi.mocked(api.getClose).mockResolvedValue(pending);
    const box = page();
    await flush();
    expect(box.textContent).toContain("Alice prepared this close, so another approver must decide.");
    expect(confirm(box)).toBeUndefined();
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
