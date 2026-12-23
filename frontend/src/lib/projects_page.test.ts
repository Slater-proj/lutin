import { describe, expect, it } from "vitest";
import { canonical } from "./areas";
import { addressOf, placeOf, PROJECT_TABS } from "./projects_page";

describe("the addresses of the Projects screen", () => {
  it("reads back what it writes, whatever the name the id was made from", () => {
    for (const part of PROJECT_TABS)
      for (const id of ["principal", "add", "map", "git", "a b/é"]) {
        const address = addressOf(id, part);
        expect(placeOf(address)).toEqual({ part, id });
        expect(canonical(address)).toBeNull(); // never taken for an address of 2.2
      }
  });

  it("names a part of the project in use, or the way to bring one in", () => {
    expect(placeOf("#/projects/tools")).toEqual({ part: "tools", id: "" });
    expect(placeOf("#/projects/add")).toEqual({ part: "add", id: "" });
    expect(placeOf("#/projects/tools/%E0%A4%A")).toEqual({ part: "tools", id: "" });
  });

  it("names nothing for the screen alone, another area or an unknown part", () => {
    for (const hash of ["#/projects", "#/projects/", "#/map/overview", "#/projects/nothing/principal", ""]) expect(placeOf(hash)).toEqual({ part: null, id: "" });
  });
});
