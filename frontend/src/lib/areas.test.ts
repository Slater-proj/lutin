import { describe, expect, it } from "vitest";
import { AREAS, areaOf, canonical, pageOf } from "./areas";
import { fromLegacy } from "./address";
import { AGENTS_GROUPS, AUTOMATIONS_GROUPS, EXTENSIONS_GROUPS, flatten, MACHINES_GROUPS, MEMORY_GROUPS, MODELS_GROUPS, SETTINGS_GROUPS } from "./menu_groups";

const PARTS: Record<string, string[]> = {
  agents: flatten(AGENTS_GROUPS),
  automations: flatten(AUTOMATIONS_GROUPS),
  extensions: flatten(EXTENSIONS_GROUPS),
  machines: flatten(MACHINES_GROUPS),
  memory: flatten(MEMORY_GROUPS),
  models: flatten(MODELS_GROUPS),
  settings: flatten(SETTINGS_GROUPS),
};

/** Every part of the menus of 2.2, by its address. */
const OF_2_2 = [
  ...["overview", "automation", "tasks", "goals", "missions", "team", "jobs", "store", "addons", "connectors"].map((id) => "#/agents/" + id),
  ...["installed", "recommended", "search", "measures", "engines", "machines"].map((id) => "#/models/" + id),
  ...["general", "knowledge", "tools", "safety", "devices", "machine", "health", "data", "api", "diagnostics", "advanced"].map((id) => "#/settings/" + id),
];

describe("the areas", () => {
  it("are read from the first part of the address, the chat when it is unknown", () => {
    expect(areaOf("#/settings/safety")).toBe("settings");
    expect(areaOf("#/map/abc")).toBe("map");
    expect(areaOf("")).toBe("chat");
    expect(areaOf("#/nowhere")).toBe("chat");
    expect(areaOf("#/constructor")).toBe("chat");
  });

  it("fit the bar of a phone: four, and « More »", () => {
    expect(AREAS.filter((area) => area.primary)).toHaveLength(4);
  });

  it("keep every address of 2.2: it leads to an area and a part that exist", () => {
    for (const address of OF_2_2) {
      const now = canonical(address) ?? address;
      const [area, part] = now.replace("#/", "").split("/");
      expect(areaOf(now), address).toBe(area);
      if (part) expect(PARTS[area], address).toContain(part);
    }
  });

  it("keep what follows the part, and never rewrite twice", () => {
    expect(canonical("#/agents/store/connectors/github")).toBe("#/extensions/store/connectors/github");
    expect(canonical("#/projects/map")).toBe("#/map");
    expect(canonical("#/projects/map/a%20b")).toBe("#/map/a%20b");
    expect(canonical("#/models/machines")).toBe("#/machines/paired");
    expect(canonical("#/settings/health")).toBe("#/machines/health");
    expect(canonical("#/map/a%20b")).toBeNull();
    expect(canonical("#/chat/0123abcd")).toBeNull();
    expect(canonical("#/projects")).toBeNull();
    expect(canonical("")).toBeNull();
  });

  it("are where the bookmarks of before 1.0 lead", () => {
    for (const old of ["#modeles", "#machines", "#reglages", "#memoire", "#sante", "#acces", "#auto"]) expect(canonical(fromLegacy(old) ?? "")).toBeNull();
  });
});

describe("the page an address shows", () => {
  it("changes with the area, the part, and the project", () => {
    expect(pageOf("#/settings/general")).not.toBe(pageOf("#/settings/data"));
    expect(pageOf("#/memory")).not.toBe(pageOf("#/models"));
    expect(pageOf("#/projects/git/one")).not.toBe(pageOf("#/projects/git/two"));
  });

  it("stays the same for what is named further in it", () => {
    expect(pageOf("#/extensions/connectors/github")).toBe(pageOf("#/extensions/connectors"));
  });
});
