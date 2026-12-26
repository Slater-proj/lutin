import { describe, expect, it } from "vitest";
import type { Choice } from "./guide";
import { downloadSize, rows, type Plan, type Preparation } from "./prepare";

const choice = (id: string, size_gb: number, installed = false): Choice =>
  ({ role: "general", context_tokens: 8192, memory_gb: 5, runs_on: "gpu", model: { id, name: id, size_gb, installed } }) as unknown as Choice;

const plan = (changes: Partial<Plan> = {}): Plan => ({
  engine: { id: "ollama", name: "Ollama", action: "install", reason: "" }, model: choice("big", 5.2), fast: choice("small", 1.4), free_gb: 100, blocker: null, ...changes,
});
const seen = (changes: Partial<Preparation> = {}): Preparation => ({ state: "idle", router: false, detected: true, steps: [], plan: plan(), ...changes });

describe("the plan of the first launch", () => {
  it("adds up what is missing, the small model only when it was asked for", () => {
    expect(downloadSize(plan(), "best")).toBe(5.2);
    expect(downloadSize(plan(), "both")).toBe(6.6);
    expect(downloadSize(plan(), "light")).toBe(1.4);
    expect(downloadSize(plan({ model: choice("big", 5.2, true) }), "best")).toBe(0);
  });

  it("lists what will be done, with what is already there marked", () => {
    expect(rows(seen(), "best").map((row) => [row.id, row.state, row.size_gb])).toEqual([["engine", "waiting", 0], ["model", "waiting", 5.2], ["settings", "waiting", 0]]);
    expect(rows(seen(), "both").map((row) => row.id)).toEqual(["engine", "fast", "model", "settings"]);
    expect(rows(seen(), "light").map((row) => [row.id, row.name])).toEqual([["engine", "Ollama"], ["model", "small"], ["settings", ""]]);
    const there = rows(seen({ plan: plan({ engine: { id: "ollama", name: "Ollama", action: "none", reason: "" }, model: choice("big", 5.2, true) }) }), "best");
    expect(there.map((row) => row.state)).toEqual(["done", "done", "waiting"]);
  });

  it("follows the steps of the server while it runs, and keeps a failure on its line", () => {
    const step = { id: "model" as const, name: "big", state: "running" as const, text: "téléchargement", done: 1, total: 2 };
    expect(rows(seen({ state: "running", plan: null, steps: [step] }), "best")).toEqual([{ ...step, said: "prepare.said.model", size_gb: 0 }]);
    const failed = rows(seen({ state: "failed", steps: [{ ...step, state: "failed", text: "No space" }] }), "best");
    expect(failed.find((row) => row.id === "model")).toMatchObject({ state: "failed", text: "No space", size_gb: 5.2 });
  });
});
