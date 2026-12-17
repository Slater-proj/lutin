import { describe, expect, it } from "vitest";
import { may, rights, setRights } from "./rights.svelte";

const SOURCES: Record<string, string> = import.meta.glob("../**/*.svelte", { query: "?raw", import: "default", eager: true });

describe("the rights of the session", () => {
  it("offers everything until the status is read, then follows it", () => {
    expect(rights.known).toBe(false);
    expect(may()).toBe(true);
    expect(may("here")).toBe(true);
    setRights({ can_configure: true, here: false });
    expect([may(), may("here"), rights.readOnly]).toEqual([true, false, false]);
    setRights({ can_configure: false, read_only: true });
    expect([may(), may("here"), rights.readOnly]).toEqual([false, false, true]);
    setRights({ can_configure: true, here: true });
    expect([may(), may("here")]).toEqual([true, true]);
  });

  it("is read in one place: no screen asks GET /status for its own right, so all of them offer and withhold alike", () => {
    expect(Object.keys(SOURCES).length).toBeGreaterThan(50);
    const own = Object.entries(SOURCES)
      .filter(([, source]) => /\(answer\) => \(?\w+ = answer\.access\.can_configure/.test(source) || /\bcanConfigure\(\)/.test(source))
      .map(([path]) => path);
    expect(own).toEqual([]);
  });
});
