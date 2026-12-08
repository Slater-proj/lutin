import { describe, expect, it } from "vitest";
import { offered, toggled, toTrash, type DerivedFile } from "./derived_files";

const files: DerivedFile[] = [
  { path: "src/a.py", state: "unchanged", offered: true, size: 12 },
  { path: "src/b.py", state: "unchanged", offered: true, size: 30 },
  { path: "notes.md", state: "changed", offered: false, size: 5 },
  { path: "../x.txt", state: "outside", offered: false, size: 0 },
];

describe("offered", () => {
  it("keeps only the files the server offers", () => {
    expect(offered(files).map((file) => file.path)).toEqual(["src/a.py", "src/b.py"]);
  });
});

describe("toggled", () => {
  it("ticks and unticks an offered file", () => {
    const one = toggled(files, [], "src/a.py", true);
    expect(one).toEqual(["src/a.py"]);
    expect(toggled(files, one, "src/a.py", false)).toEqual([]);
  });

  it("never ticks a file that is not offered", () => {
    expect(toggled(files, [], "notes.md", true)).toEqual([]);
    expect(toggled(files, [], "../x.txt", true)).toEqual([]);
    expect(toggled(files, [], "unknown.txt", true)).toEqual([]);
  });

  it("does not tick the same file twice", () => {
    expect(toggled(files, ["src/a.py"], "src/a.py", true)).toEqual(["src/a.py"]);
  });
});

describe("toTrash", () => {
  it("is empty when nothing is ticked: a plain deletion", () => {
    expect(toTrash(files, [])).toEqual([]);
  });

  it("sends the ticked files in the order of the list, never one that is not offered", () => {
    expect(toTrash(files, ["src/b.py", "notes.md", "src/a.py"])).toEqual(["src/a.py", "src/b.py"]);
  });
});
