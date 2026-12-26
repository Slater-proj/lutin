import { describe, expect, it } from "vitest";
import { difference, pairs } from "./diff_pairs";

describe("the two sides of a diff", () => {
  it("puts a changed line in front of what it was, with both numbers", () => {
    const rows = pairs("--- a\n+++ b\n@@ -1,3 +1,4 @@\n one\n-two = 2\n+two = 22\n+more\n three\n");
    expect(rows).toEqual([
      { kind: "same", before: { number: 1, text: "one" }, after: { number: 1, text: "one" } },
      { kind: "changed", before: { number: 2, text: "two = 2", part: [7, 7] }, after: { number: 2, text: "two = 22", part: [7, 8] } },
      { kind: "added", before: null, after: { number: 3, text: "more" } },
      { kind: "same", before: { number: 3, text: "three" }, after: { number: 4, text: "three" } },
    ]);
  });

  it("says where lines were left out, and keeps lines that look like a header", () => {
    const rows = pairs("--- a\n+++ b\n@@ -10,1 +10,1 @@ def f():\n--- old\n+++ new\n@@ -30 +30,0 @@\n-end\n\\ No newline at end of file\n");
    expect(rows.map((row) => ("gap" in row ? row.gap : row.kind))).toEqual(["def f():", "changed", "", "removed"]);
    expect(rows[1]).toMatchObject({ before: { number: 10, text: "-- old" }, after: { number: 10, text: "++ new" } });
  });

  it("does not point at a part when the two lines have nothing to do with each other", () => {
    expect(difference("return 1", "import os")).toBeNull();
    expect(difference("    return 1", "    raise Error")).toBeNull();
    expect(difference("abc def", "abc def")).toEqual({ before: [7, 7], after: [7, 7] });
  });

  it("draws the notice of a diff too long to be shown as a notice, not as a line of the file", () => {
    const rows = pairs("--- a\n+++ b\n@@ -1 +1,2 @@\n one\n+two\n[... 900 more characters are not shown]");
    expect(rows.map((row) => ("gap" in row ? row.gap : row.kind))).toEqual(["same", "added", "[... 900 more characters are not shown]"]);
  });

  it("reads a new file, a removed one and nothing", () => {
    expect(pairs("--- /dev/null\n+++ b\n@@ -0,0 +1,2 @@\n+a\n+b\n").map((row) => "kind" in row && row.kind)).toEqual(["added", "added"]);
    expect(pairs("--- a\n+++ /dev/null\n@@ -1 +0,0 @@\n-a\n").map((row) => "kind" in row && row.kind)).toEqual(["removed"]);
    expect(pairs("")).toEqual([]);
  });
});
