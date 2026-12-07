import { describe, expect, it } from "vitest";
import { checkTone, decimal, selfTestVerdict, gaugeShare, itemTally, linear, outcomeSegments, sparkline, summary, TONE_ORDER } from "./charts";

describe("linear", () => {
  it("maps the domain onto the range, and clamps nothing by itself", () => {
    const scale = linear([0, 10], [100, 200]);
    expect(scale(0)).toBe(100);
    expect(scale(5)).toBe(150);
    expect(scale(10)).toBe(200);
    expect(scale(20)).toBe(300);
  });
  it("puts everything in the middle when the domain is a single point", () => {
    expect(linear([4, 4], [0, 10])(4)).toBe(5);
  });
  it("can be reversed (the top of a drawing is the large values)", () => {
    expect(linear([0, 1], [50, 10])(1)).toBe(10);
  });
});

describe("summary", () => {
  it("gives the extremes, the mean and the last value", () => {
    expect(summary([10, 30, 20])).toEqual({ min: 10, max: 30, mean: 20, last: 20, count: 3 });
  });
  it("ignores what is not a finite number and says nothing for an empty series", () => {
    expect(summary([null, 5, Number.NaN, undefined, 7])).toEqual({ min: 5, max: 7, mean: 6, last: 7, count: 2 });
    expect(summary([])).toBeNull();
    expect(summary([null])).toBeNull();
  });
});

describe("sparkline", () => {
  it("draws a line through every point, the first at the left edge and the last at the right edge", () => {
    const drawn = sparkline([1, 3, 2], 100, 20, 2);
    expect(drawn?.points).toHaveLength(3);
    expect(drawn?.points[0].x).toBe(2);
    expect(drawn?.points[2].x).toBe(98);
    expect(drawn?.line.startsWith("M2,")).toBe(true);
    expect(drawn?.line.match(/L/g)).toHaveLength(2);
  });
  it("puts the largest value at the top and the smallest at the bottom, inside the padding", () => {
    const drawn = sparkline([5, 15], 100, 20, 2);
    expect(drawn?.points[1].y).toBe(2);
    expect(drawn?.points[0].y).toBe(18);
  });
  it("closes the area down to the floor of the drawing", () => {
    const drawn = sparkline([1, 2], 100, 20, 2);
    expect(drawn?.area.endsWith("L98,18L2,18Z")).toBe(true);
  });
  it("keeps a flat series in the middle instead of dividing by zero", () => {
    const drawn = sparkline([7, 7, 7], 100, 20, 2);
    expect(drawn?.points.every((point) => point.y === 10)).toBe(true);
  });
  it("draws a single measure as a point, and nothing for no measure", () => {
    const one = sparkline([4], 100, 20, 2);
    expect(one?.points).toEqual([{ x: 50, y: 10, value: 4 }]);
    expect(sparkline([], 100, 20, 2)).toBeNull();
    expect(sparkline([null, undefined], 100, 20, 2)).toBeNull();
  });
  it("skips a missing measure without shifting the others in time", () => {
    const drawn = sparkline([1, null, 3], 100, 20, 2);
    expect(drawn?.points.map((point) => point.x)).toEqual([2, 98]);
  });
});

describe("gaugeShare", () => {
  it("is the share used, from 0 to 1, and the percentage shown", () => {
    expect(gaugeShare(1, 4)).toEqual({ share: 0.25, percent: 25 });
    expect(gaugeShare(5, 4)).toEqual({ share: 1, percent: 100 });
    expect(gaugeShare(-3, 4)).toEqual({ share: 0, percent: 0 });
  });
  it("is nothing without a total", () => {
    expect(gaugeShare(1, 0)).toBeNull();
    expect(gaugeShare(1, null)).toBeNull();
    expect(gaugeShare(null, 10)).toBeNull();
  });
  it("never says 100 % for a gauge that is not quite full, nor 0 % for one that is not empty", () => {
    expect(gaugeShare(999, 1000)?.percent).toBe(99);
    expect(gaugeShare(1, 1000)?.percent).toBe(1);
  });
});

describe("outcomeSegments", () => {
  it("lays the outcomes side by side in a fixed order, with their share", () => {
    const parts = outcomeSegments({ failed: 1, completed: 3 });
    expect(parts.map((part) => part.key)).toEqual(["completed", "failed"]);
    expect(parts.map((part) => part.start)).toEqual([0, 0.75]);
    expect(parts.map((part) => part.share)).toEqual([0.75, 0.25]);
    expect(parts.map((part) => part.percent)).toEqual([75, 25]);
  });
  it("keeps an outcome it does not know, after the known ones", () => {
    expect(outcomeSegments({ weird: 1, stopped: 1 }).map((part) => part.key)).toEqual(["stopped", "weird"]);
  });
  it("takes the order it is given, for other counts than turns", () => {
    expect(outcomeSegments({ critical: 1, ok: 2, warning: 1 }, ["ok", "warning", "critical"]).map((part) => part.key)).toEqual(["ok", "warning", "critical"]);
  });
  it("leaves out what did not happen, and is empty when nothing did", () => {
    expect(outcomeSegments({ completed: 0, failed: 2 }).map((part) => part.key)).toEqual(["failed"]);
    expect(outcomeSegments({})).toEqual([]);
  });
  it("makes the percentages add up to 100", () => {
    const parts = outcomeSegments({ completed: 1, failed: 1, stopped: 1 });
    expect(parts.reduce((sum, part) => sum + part.percent, 0)).toBe(100);
  });
});

describe("decimal", () => {
  it("writes one decimal with the mark of the language", () => {
    expect(decimal(38.46, "en")).toBe("38.5");
    expect(decimal(38.46, "fr")).toBe("38,5");
    expect(decimal(40, "fr")).toBe("40,0");
  });
});

describe("itemTally", () => {
  it("counts the lines of the health by level", () => {
    expect(itemTally([{ level: "ok" }, { level: "ok" }, { level: "warning" }, { level: "critical" }])).toEqual({ ok: 2, warning: 1, critical: 1 });
  });
  it("counts a level it does not know as a warning, never as fine", () => {
    expect(itemTally([{ level: "strange" }])).toEqual({ ok: 0, warning: 1, critical: 0 });
  });
});

describe("checkTone", () => {
  it("tells a failure, information and a success apart, from the kind the server gives", () => {
    expect(checkTone({ kind: "failed", ok: false })).toBe("critical");
    expect(checkTone({ kind: "info", ok: true })).toBe("info");
    expect(checkTone({ kind: "ok", ok: true })).toBe("ok");
  });
  it("falls back on `ok` for a server that gives no kind, and never reads an unknown kind as a success", () => {
    expect(checkTone({ ok: true })).toBe("ok");
    expect(checkTone({ ok: false })).toBe("critical");
    expect(checkTone({ kind: "mystery", ok: true })).toBe("warning");
  });
  it("has a fixed order for the overview", () => {
    expect(TONE_ORDER).toEqual(["ok", "info", "warning", "critical"]);
  });
});

describe("selfTestVerdict", () => {
  it("says all works only when no check failed", () => {
    expect(selfTestVerdict({ ok: true, checks: [{ kind: "ok", ok: true }, { kind: "info", ok: true }] })).toEqual({ key: "all", failed: 0 });
    expect(selfTestVerdict({ ok: true, checks: [{ kind: "ok", ok: true }, { kind: "failed", ok: false }] })).toEqual({ key: "mostly", failed: 1 });
    expect(selfTestVerdict({ ok: false, checks: [{ kind: "failed", ok: false }, { ok: false }] })).toEqual({ key: "bad", failed: 2 });
  });
});
