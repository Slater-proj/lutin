import { describe, expect, it } from "vitest";
import { groupsOf, inScope, whenOf } from "./conversation_groups";
import type { ConversationSummary } from "./types";

const NOW = new Date(2026, 11, 23, 10, 0);
const made = (id: string, updated_at: string, more: Partial<ConversationSummary> = {}): ConversationSummary => ({ id, title: id, updated_at, message_count: 2, pinned: false, origin_machine: "", project: "", ...more });

describe("the groups of the list", () => {
  it("are by calendar day, the pinned ones first, the empty ones left out", () => {
    const list = [
      made("now", "2026-12-23T09:59:00.123"),
      made("late", "2026-12-22 23:50"),
      made("week", "2026-12-18T08:00:00"),
      made("old", "2026-12-16T08:00:00"),
      made("kept", "2025-01-01 08:00", { pinned: true }),
      made("broken", ""),
    ];
    expect(groupsOf(list, NOW).map((group) => [group.period, group.entries.map((entry) => entry.id)])).toEqual([
      ["pinned", ["kept"]],
      ["today", ["now"]],
      ["yesterday", ["late"]],
      ["week", ["week"]],
      ["older", ["old", "broken"]],
    ]);
    expect(groupsOf([], NOW)).toEqual([]);
  });

  it("say the time today and the day before that", () => {
    expect(whenOf(made("a", "2026-12-23T09:05:00"), "fr", NOW)).toBe("09:05");
    expect(whenOf(made("a", "2026-12-22T23:50:00"), "en", NOW)).toBe("22 Dec");
    expect(whenOf(made("a", ""), "en", NOW)).toBe("");
  });
});

it("the scope keeps the conversations of the project in use and those of none", () => {
  const list = [made("a", "", { project: "site" }), made("b", "", { project: "shop" }), made("c", "")];
  expect(inScope(list, "project", "site").map((entry) => entry.id)).toEqual(["a", "c"]);
  expect(inScope(list, "all", "site")).toHaveLength(3);
  expect(inScope(list, "project", "")).toHaveLength(3);
});
