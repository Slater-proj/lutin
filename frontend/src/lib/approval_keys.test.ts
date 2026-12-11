import { describe, expect, it } from "vitest";
import { approvalKey, KEY_DELAY_MS, takesFocus } from "./approval_keys";

describe("the approval answered with the keyboard", () => {
  it("approves once with Y or O and refuses with N, in either case", () => {
    for (const key of ["y", "Y", "o", "O"]) expect(approvalKey({ key }, KEY_DELAY_MS)).toBe("approve");
    for (const key of ["n", "N"]) expect(approvalKey({ key }, KEY_DELAY_MS + 1)).toBe("refuse");
  });

  it("ignores every other key: Enter and Space belong to the button that has the focus", () => {
    for (const key of ["Enter", " ", "a", "Escape", "Tab", "1"]) expect(approvalKey({ key }, 5000)).toBeNull();
  });

  it("ignores the keyboard in the first moments after the card appears", () => {
    expect(KEY_DELAY_MS).toBe(400);
    expect(approvalKey({ key: "y" }, 0)).toBeNull();
    expect(approvalKey({ key: "n" }, KEY_DELAY_MS - 1)).toBeNull();
  });

  it("ignores a shortcut, a held key and a character being composed", () => {
    expect(approvalKey({ key: "y", ctrlKey: true }, 5000)).toBeNull();
    expect(approvalKey({ key: "n", altKey: true }, 5000)).toBeNull();
    expect(approvalKey({ key: "o", metaKey: true }, 5000)).toBeNull();
    expect(approvalKey({ key: "y", repeat: true }, 5000)).toBeNull();
    expect(approvalKey({ key: "n", isComposing: true }, 5000)).toBeNull();
  });

  it("never takes the focus from a message being written", () => {
    expect(takesFocus("")).toBe(true);
    expect(takesFocus("  \n")).toBe(true);
    expect(takesFocus("oui je")).toBe(false);
  });
});
