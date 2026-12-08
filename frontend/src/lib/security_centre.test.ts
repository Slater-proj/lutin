import { describe, expect, it } from "vitest";
import { connectorState, ruleCounts, toolSummary } from "./security_centre";

describe("ruleCounts", () => {
  it("counts each effect and leaves an unknown one out", () => {
    expect(ruleCounts([{ effect: "deny" }, { effect: "ask" }, { effect: "ask" }, { effect: "allow" }, { effect: "maybe" }])).toEqual({ deny: 1, ask: 2, allow: 1 });
    expect(ruleCounts([])).toEqual({ deny: 0, ask: 0, allow: 0 });
  });
});

describe("toolSummary", () => {
  it("names the allowed tools and those among them that can write", () => {
    const tools = [
      { name: "read", read_only: true, allowed: true },
      { name: "write", read_only: false, allowed: true },
      { name: "delete", read_only: false, allowed: false },
    ];
    expect(toolSummary({ tools })).toEqual({ total: 3, allowed: ["read", "write"], writing: ["write"] });
    expect(toolSummary({ tools: [] })).toEqual({ total: 0, allowed: [], writing: [] });
  });
});

describe("connectorState", () => {
  it("says off before anything, then the error, then whether it is connected", () => {
    expect(connectorState({ active: false, connected: true, error: "x" })).toBe("off");
    expect(connectorState({ active: true, connected: false, error: "refused" })).toBe("error");
    expect(connectorState({ active: true, connected: true, error: "" })).toBe("connected");
    expect(connectorState({ active: true, connected: false, error: "" })).toBe("not_connected");
  });
});
