import { act } from "react";
import { describe, expect, it } from "vitest";
import { ControlHint, PassiveHint, TermHint } from "@/components/Hint";
import { click, mount } from "@/test/mount";

const tip = () => document.querySelector("div[aria-hidden]")?.textContent ?? null;
const wrapper = (box: HTMLElement) => box.querySelector("span[tabindex]") as HTMLElement;
const disabledButton = () => mount(<ControlHint k="common.busy" disabled><button disabled>Submit</button></ControlHint>);

describe("a hint on a disabled control", () => {
  it("opens on tap, because the wrapper receives the click", () => {
    const w = wrapper(disabledButton());
    expect(tip()).toBeNull();
    click(w);
    expect(tip()).toMatch(/\S/);
  });

  it("opens on keyboard focus and closes on Escape", () => {
    const w = wrapper(disabledButton());
    act(() => w.focus());
    expect(tip()).toMatch(/\S/);
    act(() => void document.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", bubbles: true })));
    expect(tip()).toBeNull();
  });
});

describe("the other trigger variants", () => {
  it("a term is a tab stop that opens on tap", () => {
    const box = mount(<TermHint k="common.busy">words</TermHint>);
    click(wrapper(box));
    expect(tip()).toMatch(/\S/);
  });

  it("a passive hint opens on tap but is not a tab stop", () => {
    const box = mount(<PassiveHint k="common.busy">inside a button</PassiveHint>);
    expect(box.querySelector("span[tabindex]")).toBeNull();
    click(box.querySelector("span") as HTMLElement);
    expect(tip()).toMatch(/\S/);
  });

  it("an enabled control's tap does its own work and opens nothing", () => {
    const box = mount(<ControlHint k="common.busy"><button>Go</button></ControlHint>);
    click(box.querySelector("button") as HTMLElement);
    expect(tip()).toBeNull();
  });
});
