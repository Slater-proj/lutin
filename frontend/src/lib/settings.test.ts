import { describe, expect, it } from "vitest";
import { pageOf } from "./address";
import { MACHINES_GROUPS, MEMORY_GROUPS, SETTINGS_GROUPS, flatten } from "./menu_groups";
import { FIELDS, GROUPS, GROUP_PLACES, SECTIONS, SECTION_IDS, fieldsOf, parseTyped, settingsPath, shown } from "./settings";

const field = (name: string) => FIELDS.find((item) => item.name === name)!;

describe("settings sections", () => {
  it("shows every part once, and every group of fields where its address says", () => {
    const parts: string[] = Object.values(SECTIONS).flat();
    expect(new Set(parts).size).toBe(parts.length);
    const menus: Record<string, string[]> = { settings: flatten(SETTINGS_GROUPS), memory: flatten(MEMORY_GROUPS), machines: flatten(MACHINES_GROUPS) };
    for (const group of GROUPS) {
      const [, area, id] = GROUP_PLACES[group].split("/");
      expect(menus[area], group).toContain(id);
      const drawn = (Object.keys(SECTIONS) as (keyof typeof SECTIONS)[]).filter((section) => (SECTIONS[section] as readonly string[]).includes(group));
      expect(drawn, group).toEqual(area === "settings" ? [id] : []);
    }
  });

  it("reads the section from the address, and nothing else", () => {
    expect(pageOf("#/settings/safety", SECTION_IDS)).toBe("safety");
    expect(pageOf("#settings/tools", SECTION_IDS)).toBe("tools");
    expect(pageOf("#/settings", SECTION_IDS)).toBeNull();
    expect(pageOf("#/settings/", SECTION_IDS)).toBeNull();
    expect(pageOf("#/settings/nowhere", SECTION_IDS)).toBeNull();
    expect(pageOf("#/settings/constructor", SECTION_IDS)).toBeNull();
    expect(SECTION_IDS[0]).toBe("general");
  });
});

describe("settings", () => {
  it("puts every field in a known group, once", () => {
    expect(new Set(FIELDS.map((item) => item.name)).size).toBe(FIELDS.length);
    for (const item of FIELDS) expect(GROUPS).toContain(item.group);
    for (const group of GROUPS) expect(fieldsOf(group).length).toBeGreaterThan(0);
  });

  it("reads numbers with a comma, refuses words and values out of their range", () => {
    expect(parseTyped(field("temperature"), "0,7")).toEqual({ ok: true, value: 0.7 });
    expect(parseTyped(field("temperature"), "warm")).toEqual({ ok: false, error: "number" });
    expect(parseTyped(field("temperature"), "5")).toEqual({ ok: false, error: "range" });
    expect(parseTyped(field("max_steps"), "7.5")).toEqual({ ok: false, error: "number" });
    expect(parseTyped(field("max_steps"), "12")).toEqual({ ok: true, value: 12 });
  });

  it("takes an empty box as « chosen by Lutin » only where that is allowed", () => {
    expect(parseTyped(field("top_p"), "")).toEqual({ ok: true, value: null });
    expect(parseTyped(field("temperature"), " ")).toEqual({ ok: true, value: null });
    expect(parseTyped(field("max_steps"), " ").ok).toBe(false);
  });

  it("turns lines into a list, without empty lines or spaces around", () => {
    expect(parseTyped(field("disabled_tools"), " shell \n\nweb_search\n")).toEqual({ ok: true, value: ["shell", "web_search"] });
    expect(shown(field("disabled_tools"), ["a", "b"])).toBe("a\nb");
    expect(shown(field("top_p"), null)).toBe("");
  });
});

describe("where a setting is saved", () => {
  it("what runs without approval goes to the route that asks the right to configure Lutin", () => {
    for (const name of ["commands_without_approval", "disabled_tools", "tool_command_timeout_s"]) expect(settingsPath(name)).toBe("/settings/tool-safety");
    expect(settingsPath("temperature")).toBe("/settings");
    // what widens power or destroys data, shown by the Settings screen, is saved by the route that asks the right
    const protectedFields = FIELDS.filter((field) => settingsPath(field.name) !== "/settings").map((field) => field.name);
    for (const name of ["auto_approve_writes", "auto_approve_commands", "docker_network", "docker_image", "traces", "trash_max_gb", "trash_max_days", "snapshot_max_gb", "snapshots_per_folder", "snapshots_total_gb", "learning_auto", "curator", "locked_skills", "fallback_chain", "resource_guard", "loop_guard", "conversation_backup", "ram_threshold_gb", "disk_threshold_gb", "data_cap_gb", "answer_place"]) {
      if (FIELDS.some((field) => field.name === name)) expect(protectedFields).toContain(name);
      expect(settingsPath(name)).toBe("/settings/tool-safety");
    }
    for (const name of ["model", "engine", "machine", "web", "mode", "thinking"]) expect(settingsPath(name)).toBe("/settings");
  });
});
