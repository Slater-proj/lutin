import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { counted, readingNow, settle, SETTLE_MOST_MS } from "./settle";

// A node and frames that the test draws itself: no browser here.
class Node {
  attributes = new Set<string>();
  classList = { add: (name: string): void => void this.attributes.add("." + name) };
  setAttribute = (name: string): void => void this.attributes.add(name);
  removeAttribute = (name: string): void => void this.attributes.delete(name);
  get settling(): boolean { return this.attributes.has("data-settling"); }
}
let frames: (() => void)[] = [];
const draw = (count = 1): void => {
  for (let i = 0; i < count; i++) for (const run of frames.splice(0)) run();
};
const start = (part: string): { node: Node; action: ReturnType<typeof settle> } => {
  const node = new Node();
  return { node, action: settle(node as unknown as HTMLElement, part) };
};

beforeEach(() => {
  frames = [];
  vi.useFakeTimers();
  vi.stubGlobal("requestAnimationFrame", (run: () => void) => frames.push(run));
  vi.stubGlobal("cancelAnimationFrame", () => (frames = []));
});
afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

describe("settle", () => {
  it("shows a part that reads nothing after two frames", () => {
    const { node } = start("a");
    expect(node.settling).toBe(true);
    draw(1);
    expect(node.settling).toBe(true);
    draw(1);
    expect(node.settling).toBe(false);
  });

  it("waits for the readings, and for the one an answer starts", async () => {
    let first = (): void => {};
    let second = (): void => {};
    const one = counted(() => new Promise<void>((done) => (first = done)));
    const { node } = start("a");
    draw(3);
    expect(node.settling).toBe(true);
    first();
    await one;
    draw(1);
    const two = counted(() => new Promise<void>((done) => (second = done)));
    draw(3);
    expect(node.settling).toBe(true);
    second();
    await two;
    draw(2);
    expect(node.settling).toBe(false);
  });

  it("never waits longer than its limit, even without a frame", async () => {
    let end = (): void => {};
    const long = counted(() => new Promise<void>((done) => (end = done)));
    const { node } = start("a");
    vi.advanceTimersByTime(SETTLE_MOST_MS - 1);
    expect(node.settling).toBe(true);
    vi.advanceTimersByTime(1);
    expect(node.settling).toBe(false);
    end();
    await long;
  });

  it("settles again for another part, not for the same one", () => {
    const { node, action } = start("a");
    draw(2);
    action.update("a");
    expect(node.settling).toBe(false);
    action.update("b");
    expect(node.settling).toBe(true);
  });

  it("counts a reading that fails as ended", async () => {
    await expect(counted(() => Promise.reject(new Error("cut")))).rejects.toThrow("cut");
    expect(readingNow()).toBe(0);
  });
});
