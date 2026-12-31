import { describe, expect, it } from "vitest";
import { answers, busy, offered, share, type OptionalEngine, type OptionalEngines } from "./optional_engines";

const engine = (id: string, more: Partial<OptionalEngine> = {}): OptionalEngine => ({ id, name: id, site: "", own_format: id !== "strata", possible: true, reason: "", folder: "", packs: [], converts: false, ended: "", started: false, ...more });
const seen = (more: Partial<OptionalEngines> = {}): OptionalEngines => ({
  detected: true,
  engines: [engine("strata"), engine("basalt"), engine("basalt-ada", { possible: false })],
  address: "http://127.0.0.1:8080",
  server: null,
  task: { kind: "", engine: "", running: false, text: "", error: "", done: 0, total: 0 },
  ...more,
});

describe("optional engines", () => {
  it("offers what this machine can run", () => {
    expect(offered(seen()).map((one) => one.id)).toEqual(["strata", "basalt"]);
  });

  it("says which engine answers", () => {
    const basalt = seen({ server: { basalt: true, loaded: true, percent: 100 } });
    expect(basalt.engines.map((one) => answers(basalt, one))).toEqual([false, true, true]);
    const other = seen({ server: { basalt: false, loaded: true, percent: null } });
    expect(other.engines.map((one) => answers(other, one))).toEqual([true, false, false]);
    const started = seen({ server: { basalt: true, loaded: true, percent: null }, engines: [engine("strata"), engine("basalt"), engine("basalt-ada", { started: true })] });
    expect(started.engines.map((one) => answers(started, one))).toEqual([false, false, true]);
    expect(answers(seen(), engine("strata"))).toBe(false);
  });

  it("asks again while a model loads or a file is converted", () => {
    expect(busy(seen())).toBe(false);
    expect(busy(seen({ server: { basalt: true, loaded: false, percent: 42 } }))).toBe(true);
    expect(busy(seen({ task: { ...seen().task, running: true } }))).toBe(true);
  });

  it("never says a conversion is over before it is", () => {
    expect(share(seen().task)).toBeNull();
    expect(share({ ...seen().task, done: 50, total: 100 })).toBe(50);
    expect(share({ ...seen().task, done: 120, total: 100 })).toBe(99);
  });
});
