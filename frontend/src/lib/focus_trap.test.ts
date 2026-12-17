import { describe, expect, it } from "vitest";
import { wrapTarget } from "./focus_trap";

describe("the focus of a modal dialog", () => {
  const items = ["cancel", "box", "delete"];
  it("wraps around at both ends and leaves the moves inside alone", () => {
    expect(wrapTarget(items, "delete", false)).toBe("cancel");
    expect(wrapTarget(items, "cancel", true)).toBe("delete");
    expect(wrapTarget(items, "cancel", false)).toBeNull();
    expect(wrapTarget(items, "delete", true)).toBeNull();
  });
  it("brings back a focus that is outside the dialog", () => {
    expect(wrapTarget(items, "page", false)).toBe("cancel");
    expect(wrapTarget(items, null, true)).toBe("delete");
    expect(wrapTarget([], "page", false)).toBeNull();
  });
});
