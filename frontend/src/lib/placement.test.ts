import { describe, expect, it } from "vitest";
import { contextSteps, dial, faithfulness, lighter, middle, pace, planPath, precisionName, speedText, tanks, waitText, type Plan } from "./placement";

const GIB = 2 ** 30;

function plan(change: Partial<Plan> = {}): Plan {
  return {
    level: "good", context: 32768, wanted_context: 32768,
    vram: { total: 12 * GIB, reserve: GIB, free: null, overhead: GIB, dense: 6 * GIB, conversation: 2 * GIB, experts: 0, lazy: 0 },
    ram: { total: 32 * GIB, reserve: 8 * GIB, free: null, overhead: GIB / 2, experts: 10 * GIB },
    disk: { total: 900 * GIB, free: 400 * GIB, reserve: 0, file: 16 * GIB, kind: "nvme", experts: 0, lazy: 0 },
    speed: [12, 24], estimated: false, whole_on_card: false, notes: [], summary: "", ...change,
  };
}

describe("the address of a plan", () => {
  it("sends only what is known", () => {
    expect(planPath("ollama", { ref: "qwen3:8b" })).toBe("/engines/ollama/models/plan?ref=qwen3%3A8b");
    expect(planPath("llamacpp", { ref: "a/b", revision: "x.gguf", size: 5.2e9, context: 8192, exact: true, insist: false })).toBe(
      "/engines/llamacpp/models/plan?ref=a%2Fb&revision=x.gguf&size=5200000000&context=8192&exact=1",
    );
  });
});

describe("the tanks", () => {
  it("stand at one scale for both memories, the parts from the bottom", () => {
    const [vram, ram, disk] = tanks(plan());
    expect([vram.place, ram.place, disk.place]).toEqual(["vram", "ram", "disk"]);
    expect(vram.height).toBeCloseTo(12 / 32);
    expect(ram.height).toBe(1);
    expect(vram.layers.map((layer) => layer.part)).toEqual(["overhead", "dense", "conversation"]);
    expect(vram.layers.reduce((sum, layer) => sum + layer.share, 0)).toBeCloseTo(9 / 12);
    expect(vram.room).toBe(11 * GIB);
    expect(disk.layers).toEqual([{ part: "file", bytes: 16 * GIB, share: 16 / 400 }]);
  });

  it("have no first tank without a graphics card", () => {
    const alone = plan({ vram: { total: 0, free: null } });
    expect(tanks(alone).map((tank) => tank.place)).toEqual(["ram", "disk"]);
  });

  it("count what is read on the disk inside the file", () => {
    const engram = plan({ disk: { total: null, free: null, file: 20 * GIB, kind: "nvme", experts: 0, lazy: 11 * GIB } });
    const disk = tanks(engram).at(-1);
    expect(disk?.used).toBe(20 * GIB);
    expect(disk?.layers.map((layer) => [layer.part, layer.bytes / GIB])).toEqual([["lazy", 11], ["file", 9]]);
  });

  it("are full to the brim, never beyond, when the model does not fit", () => {
    const [vram] = tanks(plan({ level: "blocked", speed: null, vram: { total: 4 * GIB, reserve: GIB, free: null, dense: 30 * GIB } }));
    expect(vram.layers.reduce((sum, layer) => sum + layer.share, 0)).toBeCloseTo(1);
    expect(vram.used).toBeGreaterThan(vram.total);
  });
});

describe("the speed", () => {
  it("is placed on a logarithm and never leaves the dial", () => {
    expect(dial(0.1)).toBe(0);
    expect(dial(10)).toBeCloseTo(0.5, 1);
    expect(dial(5000)).toBe(1);
  });

  it("is said as a range, and by what it feels like", () => {
    expect(middle([10, 40])).toBe(20);
    expect(speedText([12.3, 24.1], "fr")).toBe("12 – 24");
    expect(speedText([1.42, 1.44], "fr")).toBe("1,4");
    expect([2.34, 30, 59.6, 80.2].map((seconds) => waitText(seconds, "en"))).toEqual(["2.3 sec", "30 sec", "1 min", "1 min 20 sec"]);
    expect([pace([1, 3]), pace([4, 8]), pace([20, 40])]).toEqual(["slow", "reading", "faster"]);
  });
});

describe("the precisions", () => {
  it("are named by the end of their file", () => {
    expect(precisionName("UD-Q4_K_XL/Qwen4-35B-A3B-UD-Q4_K_XL-00001-of-00002.gguf", "x")).toBe("UD-Q4_K_XL");
    expect(precisionName("", "qwen3:8b-q4_K_M")).toBe("q4_K_M");
    expect(precisionName("", "qwen3:8b")).toBe("8b");
    expect(precisionName("4.0bpw", "x")).toBe("4.0bpw");
  });

  it("say how faithful they are, or nothing", () => {
    expect(["UD-Q2_K_XL", "Q3_K_M", "q4_K_M", "Q5_K_M", "Q8_0", "BF16", "4.0bpw", "8.0bpw", "4bit"].map(faithfulness)).toEqual([1, 2, 3, 4, 5, 5, 3, 5, 3]);
    expect(faithfulness("latest")).toBeNull();
    expect(faithfulness("Qwen3-8B")).toBeNull();
  });

  it("propose the next lighter one that can run", () => {
    const of = (size_gb: number, level: string) => ({ size_gb, fit: { level } });
    const all = [of(3, "good"), of(5, "too_big"), of(9, "too_big")];
    expect(lighter(all, all[2])).toBe(all[0]);
    expect(lighter([of(5, "too_big"), all[2]], all[2])?.size_gb).toBe(5);
    expect(lighter(all, all[0])).toBeNull();
  });
});

describe("the length of the conversation", () => {
  it("goes up to what the model was made for", () => {
    expect(contextSteps(40960)).toEqual([4096, 8192, 16384, 32768]);
    expect(contextSteps(2048)).toEqual([2048]);
  });
});
