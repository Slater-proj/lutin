import { describe, expect, it } from "vitest";
import { switchesOn } from "./conversation_options";
import type { ConversationOptions } from "./types";

const OFF: ConversationOptions = {
  mode: "general", thinking: false, web: false, dry_run: false, plan_first: false, auto_approve_writes: false, auto_approve_commands: false, num_predict: 0, mission_hours: 8,
};

describe("the switches of a conversation", () => {
  it("shows nothing when nothing is on", () => {
    expect(switchesOn(OFF, false)).toEqual([]);
  });

  it("keeps one order, the automatic approvals last", () => {
    expect(switchesOn({ ...OFF, auto_approve_commands: true, web: true, plan_first: true }, false)).toEqual(["web", "plan_first", "auto_approve_commands"]);
  });

  it("never says the web is on in strict offline mode", () => {
    expect(switchesOn({ ...OFF, web: true, thinking: true }, true)).toEqual(["thinking"]);
  });
});
