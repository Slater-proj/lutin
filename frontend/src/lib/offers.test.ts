import { describe, expect, it } from "vitest";
import { valueText, written } from "./offers";

describe("a setting that is proposed", () => {
  it("reads as a person says it", () => {
    expect(valueText("num_ctx", 32768)).toBe("32,768");
    expect(valueText("num_predict", 0)).toBe("no limit");
    expect(valueText("temperature", 0)).toBe("0");
    expect(valueText("repeat_penalty", 1.1)).toBe("1.1");
    expect(valueText("web", true)).toBe("yes");
    expect(valueText("keep_alive_min", null)).toBe("automatic");
    expect(valueText("mode", "general")).not.toBe("general");
    expect(valueText("mode", "unheard-of")).toBe("unheard-of");
  });

  it("is written under its own name, and nothing else", () => {
    expect(written({ setting: "num_ctx", value: 32768, before: 8192, scope: "everywhere", name: "", why: "", then: "" })).toEqual({ num_ctx: 32768 });
    expect(written({ setting: "num_ctx", value: 8192, before: 24576, scope: "model", name: "", why: "", then: "" })).toEqual({ num_ctx: 8192, num_ctx_auto: true });
  });
});
