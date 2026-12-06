import { describe, expect, it } from "vitest";
import { changeCount, snapshotsByFolder, trashBytes, type Snapshot } from "./recovery";

const snap = (id: string, folder: string, taken: number): Snapshot => ({ id, folder, label: "", reason: "manual", taken, partial: false, files: 1, bytes: 1 });

describe("trashBytes", () => {
  it("adds the sizes and ignores one that is not a number", () => {
    expect(trashBytes([{ size: 10 }, { size: 5 }, { size: Number.NaN }])).toBe(15);
    expect(trashBytes([])).toBe(0);
  });
});

describe("snapshotsByFolder", () => {
  it("groups by folder, the folder of the latest snapshot first and each group most recent first", () => {
    const groups = snapshotsByFolder([snap("a", "/one", 1), snap("b", "/two", 5), snap("c", "/one", 9), snap("d", "/two", 2)]);
    expect(groups.map((group) => group.folder)).toEqual(["/one", "/two"]);
    expect(groups[0].snapshots.map((s) => s.id)).toEqual(["c", "a"]);
    expect(groups[1].snapshots.map((s) => s.id)).toEqual(["b", "d"]);
  });
  it("gives no group for no snapshot", () => {
    expect(snapshotsByFolder([])).toEqual([]);
  });
});

describe("changeCount", () => {
  it("counts the three kinds of difference", () => {
    expect(changeCount({ added: ["a"], changed: ["b", "c"], deleted: [] })).toBe(3);
  });
});
