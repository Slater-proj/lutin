import { describe, expect, it } from "vitest";
import { suggest } from "./slash";
import { firstLine, listKey, written } from "./slash_list.svelte";

describe("the list of commands from the keyboard", () => {
  const list = suggest("/he"); // help, health

  it("goes down and up, and round", () => {
    expect(list.map((entry) => entry.name)).toEqual(["help", "health"]);
    expect(listKey("ArrowDown", list, 0, "he", false)).toEqual({ kind: "move", at: 1 });
    expect(listKey("ArrowDown", list, 1, "he", true)).toEqual({ kind: "move", at: 0 });
    expect(listKey("ArrowUp", list, 0, "he", false)).toEqual({ kind: "move", at: 1 });
  });

  it("runs the marked command on Enter, and only writes one that takes something", () => {
    expect(listKey("Enter", list, 0, "he", false)).toEqual({ kind: "pick", run: true });
    const rename = suggest("/ren");
    expect(listKey("Enter", rename, 0, "ren", false)).toEqual({ kind: "pick", run: false });
    expect(written(rename[0])).toBe("/rename ");
    expect(listKey("Tab", list, 1, "he", true)).toEqual({ kind: "pick", run: false });
    expect(written(list[1])).toBe("/health");
  });

  it("lets Enter send a name written whole, unless the arrows chose another line", () => {
    const models = suggest("/model"); // model, models
    expect(firstLine(models, "model")).toBe(0);
    expect(listKey("Enter", models, 0, "model", false)).toBeNull();
    expect(listKey("Enter", models, 1, "model", true)).toEqual({ kind: "pick", run: true });
    expect(firstLine(suggest("/models"), "models")).toBe(0);
  });

  it("closes on Escape, and leaves every key alone when nothing is listed", () => {
    expect(listKey("Escape", list, 0, "he", false)).toEqual({ kind: "close" });
    for (const key of ["ArrowDown", "Enter", "Tab", "Escape"]) expect(listKey(key, [], 0, "", false)).toBeNull();
    expect(listKey("a", list, 0, "he", false)).toBeNull();
  });
});
