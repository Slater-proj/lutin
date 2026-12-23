import { describe, expect, it } from "vitest";
import { AGENTS_GROUPS, AUTOMATIONS_GROUPS, EXTENSIONS_GROUPS, JOURNAL_GROUPS, MACHINES_GROUPS, MEMORY_GROUPS, MODELS_GROUPS, SETTINGS_GROUPS, flatten, visibleGroups } from "./menu_groups";
import { SECTION_IDS } from "./settings";
import { catalogue } from "./messages.all";
import type { MessageKey } from "./messages";

describe("the groups of the menus", () => {
  it("name every section of Settings once, in no other order than the groups'", () => {
    expect(flatten(SETTINGS_GROUPS).slice().sort()).toEqual([...SECTION_IDS].sort());
  });

  it("have a heading in both languages for each group and a label for each part", () => {
    const prefixes: [string, readonly { id: string; ids: readonly string[] }[], (id: string) => string][] = [
      ["settings", SETTINGS_GROUPS, (id) => "settings.s." + id],
      ["agents", AGENTS_GROUPS, (id) => "agents.tab." + id],
      ["models", MODELS_GROUPS, (id) => "models.tab_" + id],
      ["machines", MACHINES_GROUPS, (id) => "machines.tab." + id],
    ];
    for (const id of [...flatten(AUTOMATIONS_GROUPS), ...flatten(EXTENSIONS_GROUPS)]) {
      expect(catalogue.en[("agents.tab." + id) as MessageKey], id + " in English").toBeTruthy();
      expect(catalogue.fr[("agents.tab." + id) as MessageKey], id + " in French").toBeTruthy();
    }
    for (const id of flatten(MEMORY_GROUPS)) {
      expect(catalogue.en[("memory.tab." + id) as MessageKey], id + " in English").toBeTruthy();
      expect(catalogue.fr[("memory.tab." + id) as MessageKey], id + " in French").toBeTruthy();
    }
    for (const id of flatten(JOURNAL_GROUPS)) {
      expect(catalogue.en[("journal.tab." + id) as MessageKey], id + " in English").toBeTruthy();
      expect(catalogue.fr[("journal.tab." + id) as MessageKey], id + " in French").toBeTruthy();
    }
    for (const [screen, groups, labelKey] of prefixes) {
      for (const group of groups) {
        for (const key of [screen + ".group." + group.id, ...group.ids.map(labelKey)]) {
          expect(catalogue.en[key as MessageKey], key + " in English").toBeTruthy();
          expect(catalogue.fr[key as MessageKey], key + " in French").toBeTruthy();
        }
      }
    }
  });

  it("never repeat a part, and keep the first part of each screen first", () => {
    for (const groups of [SETTINGS_GROUPS, AGENTS_GROUPS, AUTOMATIONS_GROUPS, EXTENSIONS_GROUPS, JOURNAL_GROUPS, MACHINES_GROUPS, MEMORY_GROUPS, MODELS_GROUPS]) {
      const all = flatten(groups);
      expect(new Set(all).size).toBe(all.length);
    }
    expect(flatten(SETTINGS_GROUPS)[0]).toBe("general");
    expect(flatten(AGENTS_GROUPS)[0]).toBe("overview");
    expect(flatten(MODELS_GROUPS)[0]).toBe("installed");
  });

  it("leaves the experts' group out until advanced mode is on, except for a part being read", () => {
    const ids = (advanced: boolean, current: string | null): string[] => visibleGroups(SETTINGS_GROUPS, advanced, current).map((group) => group.id);
    expect(ids(false, null)).toEqual(["daily", "safety"]);
    expect(ids(false, "general")).toEqual(["daily", "safety"]);
    expect(ids(true, "general")).toEqual(["daily", "safety", "expert"]);
    expect(ids(false, "diagnostics")).toEqual(["daily", "safety", "expert"]); // an address or a link to it: not shut out
    expect(visibleGroups(AGENTS_GROUPS, false, null)).toHaveLength(AGENTS_GROUPS.length); // only Settings has experts' parts
    expect(visibleGroups(MODELS_GROUPS, false, null)).toHaveLength(MODELS_GROUPS.length);
  });
});
