import { describe, expect, it } from "vitest";
import { tuningRows, type Tuning } from "./moe_tuning";

const TUNING: Tuning = {
  state: "done",
  model: "qwen3-30b-a3b",
  layers: 40,
  current: 40,
  trials: [
    { cpu_moe_layers: 0, tokens_per_s: 10, error: "" },
    { cpu_moe_layers: 40, tokens_per_s: 11, error: "" },
    { cpu_moe_layers: 20, tokens_per_s: 15, error: "" },
    { cpu_moe_layers: 10, tokens_per_s: null, error: "cudaMalloc failed" },
  ],
  best: 20,
  advice: "",
};

describe("the search for the best experts placement", () => {
  it("one row per setting tried, in order, the current and the proposed one said", () => {
    const rows = tuningRows(TUNING);
    expect(rows.map((row) => row.layers)).toEqual([0, 40, 20, 10]);
    expect(rows[0].label).toContain("(0)");
    expect(rows[1].label).toContain("40");
    expect(rows[1].label).toMatch(/\((actuel|current)\)$/);
    expect(rows.map((row) => row.best)).toEqual([false, false, true, false]);
    expect(rows[2].result).toContain("15");
    expect(rows[3].result).not.toContain("cudaMalloc");
  });

  it("nothing tried yet, no row", () => {
    expect(tuningRows({ ...TUNING, trials: [], best: null })).toEqual([]);
  });
});
