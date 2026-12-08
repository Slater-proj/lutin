import { describe, expect, it } from "vitest";
import { shown, skillCounts, thirdPartyCounts, waitingByKind } from "./learning_centre";

describe("skillCounts", () => {
  it("counts the skills and the locked ones", () => {
    expect(skillCounts([{ name: "a", locked: true }, { name: "b", locked: false }, { name: "c", locked: true }])).toEqual({ total: 3, locked: 2 });
    expect(skillCounts([])).toEqual({ total: 0, locked: 0 });
  });
});

describe("waitingByKind", () => {
  it("counts each kind of skill proposal, and ignores the others", () => {
    expect(waitingByKind([{ kind: "skill_new" }, { kind: "skill_merge" }, { kind: "skill_merge" }, { kind: "skill_archive" }, { kind: "fact" }])).toEqual({ total: 4, created: 1, merged: 2, archived: 1 });
  });
});

describe("thirdPartyCounts", () => {
  it("counts the skills that wait for a validation: in quarantine or altered", () => {
    expect(thirdPartyCounts([{ state: "validated" }, { state: "quarantine" }, { state: "altered" }])).toEqual({ total: 3, toValidate: 2 });
  });
});

describe("shown", () => {
  it("shows a dash for a figure that could not be read, and zero as zero", () => {
    expect(shown(null)).toBe("—");
    expect(shown(0)).toBe("0");
  });
});
