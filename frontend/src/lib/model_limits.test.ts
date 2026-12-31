import { describe, expect, it } from "vitest";
import { scale, short, type Limits } from "./model_limits";

const limits = (changes: Partial<Limits>): Limits => ({ running: false, busy: false, step: "", trials: [], error: "", sizes: [4096, 8192, 16384], codes: 3, measure: null, thinking_default: false, ...changes });
const trial = (tokens: number, found: number) => ({ tokens, found, seconds: 1 });

describe("how far a model follows", () => {
  it("marks what was held, where it was lost and what was not tried", () => {
    const measure = { date: "", trials: [trial(4000, 3), trial(8100, 1)], window: 5632, ignored: false, thinking: null, advice: [] };
    expect(scale(limits({ measure })).map((step) => step.mark)).toEqual(["held", "lost", "untried"]);
    expect(scale(limits({})).map((step) => step.mark)).toEqual(["untried", "untried", "untried"]);
  });

  it("follows the measure under way, not the one before", () => {
    const running = limits({ running: true, step: "length", trials: [trial(4000, 3)] });
    expect(scale(running).map((step) => step.mark)).toEqual(["held", "next", "untried"]);
    expect(scale({ ...running, step: "thinking" }).map((step) => step.mark)).toEqual(["held", "untried", "untried"]);
  });

  it("writes the lengths short", () => {
    expect(short(16384)).toBe("16\u202fk");
  });
});
