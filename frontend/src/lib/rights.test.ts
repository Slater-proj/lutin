import { describe, expect, it } from "vitest";
import { may, rights, setRights } from "./rights.svelte";

describe("the rights of the session", () => {
  it("offers everything until the status is read, then follows it", () => {
    expect(rights.known).toBe(false);
    expect(may()).toBe(true);
    expect(may("here")).toBe(true);
    setRights({ can_configure: true, here: false });
    expect([may(), may("here"), rights.readOnly]).toEqual([true, false, false]);
    setRights({ can_configure: false, read_only: true });
    expect([may(), may("here"), rights.readOnly]).toEqual([false, false, true]);
    setRights({ can_configure: true, here: true });
    expect([may(), may("here")]).toEqual([true, true]);
  });
});
