import { describe, expect, it } from "vitest";
import { changeBody, creationBody, formOf, missedOf, needsAttention, ofConversation, valid, type Heartbeat } from "./heartbeats";

const beat = (extra: Partial<Heartbeat> = {}): Heartbeat => ({
  id: "heartbeat-1",
  conversation: "c1",
  title: "",
  enabled: false,
  state: "paused",
  every_minutes: 30,
  idle_minutes: 10,
  checklist: "Look",
  next_tick: "",
  last_tick: "",
  last_outcome: "",
  runs: 0,
  history: [],
  ...extra,
});

describe("ofConversation", () => {
  it("finds the heartbeat of a conversation, or none", () => {
    expect(ofConversation([beat(), beat({ id: "heartbeat-2", conversation: "c2" })], "c2")?.id).toBe("heartbeat-2");
    expect(ofConversation([beat()], "c9")).toBeNull();
  });
});

describe("the form", () => {
  it("accepts a period of 5 to 1440 minutes and an idle delay of 1 to 1440", () => {
    expect(valid({ every: 5, idle: 1, checklist: "" })).toBe(true);
    expect(valid({ every: 4, idle: 10, checklist: "" })).toBe(false);
    expect(valid({ every: 1441, idle: 10, checklist: "" })).toBe(false);
    expect(valid({ every: 30, idle: 0, checklist: "" })).toBe(false);
    expect(valid({ every: 30.5, idle: 10, checklist: "" })).toBe(false);
    expect(valid({ every: 30, idle: 10, checklist: "x".repeat(2001) })).toBe(false);
  });
  it("creates a heartbeat that is off, without an empty checklist", () => {
    expect(creationBody("c1", { every: 30, idle: 10, checklist: " " })).toEqual({ conversation: "c1", every_minutes: 30, idle_minutes: 10, enabled: false });
    expect(creationBody("c1", { every: 60, idle: 5, checklist: " Check mail " })).toEqual({ conversation: "c1", every_minutes: 60, idle_minutes: 5, enabled: false, checklist: "Check mail" });
  });
  it("sends only what changed", () => {
    const current = beat();
    expect(changeBody(current, formOf(current))).toEqual({});
    expect(changeBody(current, { every: 45, idle: 10, checklist: "Look" })).toEqual({ every_minutes: 45 });
    expect(changeBody(current, { every: 30, idle: 3, checklist: "Look again" })).toEqual({ idle_minutes: 3, checklist: "Look again" });
  });
});

describe("history and attention", () => {
  it("counts the missed ticks a line stands for, never below zero", () => {
    expect(missedOf({ missed: 3 })).toBe(3);
    expect(missedOf({ missed: -1 })).toBe(0);
  });
  it("says what asks for a person", () => {
    expect(needsAttention({ last_outcome: "attention" })).toBe(true);
    expect(needsAttention({ last_outcome: "error" })).toBe(true);
    expect(needsAttention({ last_outcome: "ok" })).toBe(false);
    expect(needsAttention({ last_outcome: "yielded" })).toBe(false);
  });
});
