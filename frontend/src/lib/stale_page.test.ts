import { describe, expect, it } from "vitest";
import { mayReload } from "./stale_page.svelte";

describe("a page whose token is refused", () => {
  it("loads itself again once, not in a circle", () => {
    let kept: string | null = null;
    const storage = { getItem: () => kept, setItem: (_: string, value: string) => void (kept = value) };
    const start = 1_800_000_000_000;
    expect(mayReload(storage, start)).toBe(true);
    expect(mayReload(storage, start + 2000)).toBe(false);
    expect(mayReload(storage, start + 120_000)).toBe(true); // another restart, later
  });

  it("does not when the tab cannot remember it", () => {
    expect(mayReload(null, 1_800_000_000_000)).toBe(false);
    expect(mayReload({ getItem: () => null, setItem: () => undefined }, 1_800_000_000_000)).toBe(false);
    expect(mayReload({ getItem: () => { throw new Error("blocked"); }, setItem: () => undefined }, 1_800_000_000_000)).toBe(false);
  });
});
