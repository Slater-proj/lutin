import { describe, expect, it } from "vitest";
import { body, choices, cleanCommand } from "./project_permissions";

describe("project permissions", () => {
  it("lists the granted commands ticked, then the proposed ones, each once", () => {
    const list = choices({ project: "p", commands: ["npm test"], edits: false, granted: 1, applies: true, proposed: ["npm run build", "npm test"] });
    expect(list).toEqual([
      { command: "npm test", ticked: true },
      { command: "npm run build", ticked: false },
    ]);
    expect(body(list, true)).toEqual({ commands: ["npm test"], edits: true });
  });

  it("keeps only exact commands typed by hand", () => {
    expect(cleanCommand("  npm   run  lint ")).toBe("npm run lint");
    for (const refused of ["npm *", "a && b", "a; b", "a | b", "a > f", "echo $(x)", "echo `x`", "a\nb", "   "]) {
      expect(cleanCommand(refused)).toBe("");
    }
  });
});
