import { describe, expect, it } from "vitest";
import { closeKey, comingFor, figures, fraction, nextDelay, percent, placeOf, sampled, speedOf, timeLeft, visible, type ActivityItem, type Sample } from "./activity";

function item(over: Partial<ActivityItem> = {}): ActivityItem {
  return { id: "engine:x", kind: "engine", name: "X", action: "install", state: "running", text: "", done: 0, total: 0, finished_at: 0, target: "", stop: "", ...over };
}

describe("fraction and percent", () => {
  it("reads how far a task is, and says nothing when its size is unknown", () => {
    expect(fraction(item({ done: 3, total: 12 }))).toBe(0.25);
    expect(percent(item({ done: 3, total: 12 }), "fr")).toBe("25\u00a0%");
    expect(percent(item({ done: 3, total: 12 }), "en")).toBe("25%");
    expect(fraction(item({ done: 0, total: 0 }))).toBeNull();
    expect(percent(item({ done: 5, total: 0 }), "fr")).toBe("");
  });

  it("never goes past the ends", () => {
    expect(fraction(item({ done: 20, total: 10 }))).toBe(1);
    expect(fraction(item({ done: -4, total: 10 }))).toBe(0);
  });
});

describe("the speed and the time left", () => {
  const read = (...readings: [number, number][]): Sample[] => readings.reduce<Sample[]>((kept, [at, done]) => sampled(kept, at, done), []);

  it("counts over the last readings, and forgets them when a download starts again from less", () => {
    expect(speedOf(read([0, 0], [2000, 80e6]))).toBe(40e6);
    expect(speedOf(read([0, 0]))).toBe(0);
    expect(speedOf(read([0, 0], [60_000, 1e9], [62_000, 1.02e9]))).toBe(10e6);
    expect(speedOf(read([0, 5e9], [2000, 1e6]))).toBe(0);
  });

  it("says it in words a person uses", () => {
    expect(timeLeft({ done: 0, total: 6e9 }, 10e6, "fr")).toBe("encore 10 min");
    expect(timeLeft({ done: 0, total: 60e9 }, 10e6, "fr")).toBe("encore 1 h 40 min");
    expect(timeLeft({ done: 5.9e9, total: 6e9 }, 10e6, "en")).toBe("less than a minute");
    expect(timeLeft({ done: 0, total: 0 }, 10e6, "fr")).toBe("");
    expect(timeLeft({ done: 0, total: 6e9 }, 0, "fr")).toBe("");
  });

  it("writes the same line for every engine, and believes a program that gives its own speed", () => {
    expect(figures(item({ done: 3.2e9, total: 14.8e9, text: "téléchargement" }), 45e6, "en").replaceAll("\u00a0", " ")).toBe("3.2 GB of 14.8 GB · 45 MB/s · 5 min left");
    expect(figures(item({ done: 3.2e9, total: 14.8e9, text: "3,2 / 14,8 Go · 45 Mo/s" }), 9e6, "fr")).toBe("3,2 / 14,8 Go · 45 Mo/s");
    expect(figures(item({ text: "Installation…" }), 0, "fr")).toBe("Installation…");
  });
});

describe("the card of a model that comes down", () => {
  it("finds it whichever precision was chosen, never another model", () => {
    const items = [item({ target: "author/Model-GGUF@sub/Model-Q4_K_M.gguf" }), item({ id: "model:q", kind: "model", target: "qwen3:8b-q8_0" })];
    expect(comingFor(items, "author/Model-GGUF")).toBe(items[0]);
    expect(comingFor(items, "", "qwen3:8b")).toBe(items[1]);
    expect(comingFor(items, "qwen3:8")).toBeNull();
    expect(comingFor(items, "author/Model")).toBeNull();
    expect(comingFor([item({ target: "a/b", state: "done" })], "a/b")).toBeNull();
  });

  it("leads to where it will be found", () => {
    expect(placeOf(item())).toBe("#/models/engines");
    expect(placeOf(item({ target: "a/b" }))).toBe("#/models/installed");
    expect(placeOf(item({ kind: "lutin", action: "update" }))).toBe("#/settings/general/version");
  });
});

describe("visible", () => {
  it("puts what runs first and hides only what the person closed", () => {
    const failed = item({ id: "engine:a", state: "failed", finished_at: 100, text: "no space" });
    const running = item({ id: "model:b", kind: "model", state: "running" });
    const done = item({ id: "engine:c", state: "done", finished_at: 200 });
    expect(visible([failed, running, done], new Set()).map((entry) => entry.id)).toEqual(["model:b", "engine:a", "engine:c"]);
    expect(visible([failed, running, done], new Set([closeKey(failed)])).map((entry) => entry.id)).toEqual(["model:b", "engine:c"]);
  });

  it("shows a task that fails again after the error was closed", () => {
    const first = item({ state: "failed", finished_at: 100 });
    const again = item({ state: "failed", finished_at: 300 });
    expect(visible([again], new Set([closeKey(first)]))).toHaveLength(1);
  });

  it("never hides a task that runs, even when the same id was closed before", () => {
    const old = item({ state: "failed", finished_at: 100 });
    expect(visible([item()], new Set([closeKey(old), closeKey(item())]))).toHaveLength(1);
  });
});

describe("nextDelay", () => {
  it("asks quickly while something runs and slowly when nothing does", () => {
    expect(nextDelay([item()])).toBe(1500);
    expect(nextDelay([item({ state: "done", finished_at: 1 })])).toBe(4000);
    expect(nextDelay([])).toBe(6000);
  });
});
