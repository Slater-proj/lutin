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

  it("leave out the marks made for programs: the name of the one file, the line numbers", () => {
    const one = "--- before/a.txt\n+++ after/a.txt\n@@ -0,0 +1,2 @@\n+first\n+second\n@@ -9,1 +11,1 @@\n-old\n+new\n";
    expect(diffLines(one).map((entry) => entry.line)).toEqual(["+first", "+second", "⋯", "-old", "+new"]);
    const two = "--- a/x\n+++ b/x\n@@ -1 +1 @@\n-1\n+2\n--- a/y\n+++ b/y\n@@ -1 +1 @@\n-3\n+4\n";
    expect(diffLines(two).map((entry) => entry.line)).toEqual(["--- a/x", "+++ b/x", "-1", "+2", "--- a/y", "+++ b/y", "-3", "+4"]);
  });

  it("do not take a removed line of dashes for a heading", () => {
    expect(diffLines("@@ -1,2 +1,1 @@\n--- \n+++i;")).toEqual([{ line: "--- ", kind: "del" }, { line: "+++i;", kind: "add" }]);
  });

  it("drop the empty line a final break leaves, and keep the ones inside", () => {
    expect(diffLines("a\n\n+b\n").map((entry) => entry.line)).toEqual(["a", "", "+b"]);
    expect(diffLines("+only")).toEqual([{ line: "+only", kind: "add" }]);
  });
});
