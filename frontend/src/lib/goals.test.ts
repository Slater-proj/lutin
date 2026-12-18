import { describe, expect, it } from "vitest";
import { actionsFor, continueBody, creatable, creationBody, criteriaOf, goalsDelay, inRange, needsPerson } from "./goals";

const form = { title: " Notes ", goal: " Read the notes ", criteria: "1. It was read\n2. It was summed up", project: "p1", hours: 8, cycles: 30, autonomous: false };

describe("actionsFor", () => {
  it("offers pause for what is at work", () => {
    expect(actionsFor("running")).toEqual(["pause", "cancel"]);
  });
  it("offers accept, not pause, for what waits for an approval", () => {
    expect(actionsFor("waiting_approval")).toEqual(["continue", "accept", "cancel"]);
  });
  it("offers continue and accept for what stopped", () => {
    expect(actionsFor("blocked")).toEqual(["continue", "accept", "cancel"]);
    expect(actionsFor("paused")).toEqual(["continue", "accept", "cancel"]);
    expect(actionsFor("failed")).toEqual(["continue", "cancel", "delete"]);
  });
  it("offers nothing on a finished goal", () => {
    expect(actionsFor("completed")).toEqual(["delete"]);
    expect(actionsFor("cancelled")).toEqual(["delete"]);
  });
});

describe("needsPerson", () => {
  it("says a blocked goal, a review and a question wait for a person", () => {
    expect(needsPerson({ state: "blocked", verdict: "BLOCKED", question: "" })).toBe(true);
    expect(needsPerson({ state: "paused", verdict: "NEEDS_REVIEW", question: "" })).toBe(true);
    expect(needsPerson({ state: "running", verdict: "", question: "Which one?" })).toBe(true);
    expect(needsPerson({ state: "running", verdict: "CONTINUE", question: "" })).toBe(false);
    expect(needsPerson({ state: "cancelled", verdict: "", question: "old" })).toBe(false);
  });
});

describe("the creation form", () => {
  it("takes one criterion per line, without numbering", () => {
    expect(criteriaOf("1. a\n\n- b")).toEqual(["a", "b"]);
    expect(creationBody(form)).toEqual({ title: "Notes", goal: "Read the notes", criteria: ["It was read", "It was summed up"], project: "p1", hours: 8, cycles: 30, autonomous: false });
  });
  it("needs a goal, 1 to 10 criteria, a folder and a budget in range", () => {
    expect(creatable(form)).toBe(true);
    expect(creatable({ ...form, goal: " " })).toBe(false);
    expect(creatable({ ...form, criteria: "" })).toBe(false);
    expect(creatable({ ...form, criteria: Array.from({ length: 11 }, (_, i) => "c" + i).join("\n") })).toBe(false);
    expect(creatable({ ...form, project: "" })).toBe(false);
    expect(creatable({ ...form, hours: 73 })).toBe(false);
    expect(creatable({ ...form, cycles: 0 })).toBe(false);
  });
  it("checks a range on whole numbers", () => {
    expect(inRange(8, { min: 1, max: 72 })).toBe(true);
    expect(inRange(1.5, { min: 1, max: 72 })).toBe(false);
    expect(inRange("8", { min: 1, max: 72 })).toBe(false);
  });
});

describe("continueBody", () => {
  it("sends only what was filled", () => {
    expect(continueBody({ note: " ", hours: null, cycles: null })).toEqual({ action: "continue" });
    expect(continueBody({ note: " go on ", hours: 2, cycles: 10 })).toEqual({ action: "continue", note: "go on", add_hours: 2, add_cycles: 10 });
  });
});

describe("goalsDelay", () => {
  it("reads often while a goal is at work", () => {
    expect(goalsDelay([{ state: "running" }])).toBe(3000);
    expect(goalsDelay([{ state: "paused" }])).toBe(15000);
  });
});
