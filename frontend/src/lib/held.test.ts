import { describe, expect, it } from "vitest";
import { held } from "./held";

describe("a box that keeps a choice on the server", () => {
  it("goes back to what the server holds once the request has ended", () => {
    const box = { checked: true } as HTMLInputElement; // pressed: it was off
    const action = held(box, { value: false, busy: false });
    action.update({ value: false, busy: true });
    expect(box.checked).toBe(true); // not while it is asked
    action.update({ value: false, busy: false }); // refused
    expect(box.checked).toBe(false);
    action.update({ value: true, busy: false }); // taken
    expect(box.checked).toBe(true);
  });
});
