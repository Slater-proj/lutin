import { describe, expect, it } from "vitest";
import { editedSteps } from "./plan";

describe("editedSteps", () => {
  it("takes one step per non-empty line, without its numbering", () => {
    expect(editedSteps("1. Read\n\n2) Write\n- Check\n* Ship\nplain")).toEqual(["Read", "Write", "Check", "Ship", "plain"]);
  });

  it("keeps a number that is part of the text", () => {
    expect(editedSteps("Update 3 files")).toEqual(["Update 3 files"]);
  });

  it("cuts a step at 240 characters, as the server", () => {
    expect(editedSteps("x".repeat(300))[0]).toHaveLength(240);
  });

  it("gives nothing for blank text", () => {
    expect(editedSteps("  \n \n")).toEqual([]);
  });
});
