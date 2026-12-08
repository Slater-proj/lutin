import { describe, expect, it } from "vitest";
import { importQuery, newestOf, sourceNames } from "./history_import";

describe("importing a history", () => {
  it("keeps everything unless a whole number above zero was typed", () => {
    expect(newestOf("")).toBe(0);
    expect(newestOf("  ")).toBe(0);
    expect(newestOf("50")).toBe(50);
    expect(newestOf(" 7 ")).toBe(7);
    expect(newestOf("-3")).toBe(0);
    expect(newestOf("2.5")).toBe(0);
    expect(newestOf("many")).toBe(0);
  });

  it("asks the server for a limit only when there is one", () => {
    expect(importQuery(0)).toBe("");
    expect(importQuery(25)).toBe("?newest=25");
  });

  it("names the sources the way people write them", () => {
    expect(sourceNames(["chatgpt", "claude"])).toBe("ChatGPT, Claude");
    expect(sourceNames(["other"])).toBe("other");
  });
});
