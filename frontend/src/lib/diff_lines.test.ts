import { describe, expect, it } from "vitest";
import { diffLines, kindOf } from "./diff_lines";

describe("the lines of a diff", () => {
  it("tell the added, the removed, the headings and the unchanged apart", () => {
    expect(kindOf("+x = 1")).toBe("add");
    expect(kindOf("-x = 0")).toBe("del");
    expect(kindOf("+++ after/file.py")).toBe("head");
    expect(kindOf("--- before/file.py")).toBe("head");
    expect(kindOf("@@ -1,2 +1,2 @@")).toBe("hunk");
    expect(kindOf(" def f():")).toBe("");
    expect(kindOf("")).toBe("");
  });

  it("drop the empty line a final break leaves, and keep the ones inside", () => {
    expect(diffLines("a\n\n+b\n").map((entry) => entry.line)).toEqual(["a", "", "+b"]);
    expect(diffLines("+only")).toEqual([{ line: "+only", kind: "add" }]);
  });
});
