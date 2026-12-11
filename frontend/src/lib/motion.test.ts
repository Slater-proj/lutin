import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { applyMotion, effectiveMotion, MOTIONS, readMotion, watchMotion } from "./motion";

// A page without a browser: what the module reads and writes on <html>, in the storage and from the system.
function fakePage(reduces: boolean) {
  const attributes = new Map<string, string>();
  const stored = new Map<string, string>();
  const systemListeners: (() => void)[] = [];
  const pageListeners: (() => void)[] = [];
  const query = { matches: reduces, addEventListener: (_: string, listener: () => void) => systemListeners.push(listener) };
  const page = {
    hidden: false,
    documentElement: {
      setAttribute: (name: string, value: string) => attributes.set(name, value),
      removeAttribute: (name: string) => attributes.delete(name),
    },
    addEventListener: (_: string, listener: () => void) => pageListeners.push(listener),
  };
  vi.stubGlobal("document", page);
  vi.stubGlobal("window", { matchMedia: () => query });
  vi.stubGlobal("localStorage", {
    getItem: (key: string) => stored.get(key) ?? null,
    setItem: (key: string, value: string) => stored.set(key, value),
    removeItem: (key: string) => stored.delete(key),
  });
  return { attributes, stored, query, page, system: () => systemListeners.forEach((f) => f()), visibility: () => pageListeners.forEach((f) => f()) };
}

describe("the setting « Animations »", () => {
  afterEach(() => vi.unstubAllGlobals());

  it("follows the system unless the person chose", () => {
    expect(MOTIONS).toEqual(["system", "full", "reduced", "none"]);
    expect(effectiveMotion("system", false)).toBe("full");
    expect(effectiveMotion("system", true)).toBe("reduced"); // a remote desktop asks for less motion
    expect(effectiveMotion("full", true)).toBe("full"); // the person's choice wins
    expect(effectiveMotion("none", false)).toBe("none");
  });

  it("is kept in this browser and put on the page at once", () => {
    const fake = fakePage(true);
    expect(readMotion()).toBe("system");
    applyMotion("system");
    expect(fake.attributes.get("data-motion")).toBe("reduced");
    expect(fake.stored.size).toBe(0); // « like the system » keeps nothing
    applyMotion("full");
    expect(fake.attributes.get("data-motion")).toBe("full");
    expect(readMotion()).toBe("full");
    applyMotion("none");
    expect(fake.attributes.get("data-motion")).toBe("none");
    expect(fake.stored.get("lutin.motion")).toBe("none");
  });

  it("reads an unknown or refused storage as the system's choice", () => {
    const fake = fakePage(false);
    fake.stored.set("lutin.motion", "fast");
    expect(readMotion()).toBe("system");
    vi.stubGlobal("localStorage", {
      getItem: () => {
        throw new Error("refused");
      },
    });
    expect(readMotion()).toBe("system");
  });

  describe("while the page lives", () => {
    let fake: ReturnType<typeof fakePage>;
    beforeEach(() => {
      fake = fakePage(false);
    });

    it("follows a change of the system only when the choice is the system's", () => {
      applyMotion("system");
      watchMotion();
      fake.query.matches = true;
      fake.system();
      expect(fake.attributes.get("data-motion")).toBe("reduced");
      applyMotion("full");
      fake.query.matches = false;
      fake.system();
      fake.query.matches = true;
      fake.system();
      expect(fake.attributes.get("data-motion")).toBe("full");
    });

    it("marks the page hidden while it is out of sight", () => {
      watchMotion();
      expect(fake.attributes.has("data-hidden")).toBe(false);
      fake.page.hidden = true;
      fake.visibility();
      expect(fake.attributes.get("data-hidden")).toBe("");
      fake.page.hidden = false;
      fake.visibility();
      expect(fake.attributes.has("data-hidden")).toBe(false);
    });
  });
});
