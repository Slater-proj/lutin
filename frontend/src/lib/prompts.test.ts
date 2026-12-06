import { describe, expect, it } from "vitest";
import { isCommandName, PROMPT_NAME, promptRequest } from "./prompts";
import { parse, suggest } from "./slash";

describe("the prompt library in the Chat", () => {
  it("lists, saves and deletes from what follows « /prompt »", () => {
    expect(promptRequest("")).toEqual({ kind: "list" });
    expect(promptRequest(" list ")).toEqual({ kind: "list" });
    expect(promptRequest("save Recap Résume ce texte :\n$ARGUMENTS")).toEqual({ kind: "save", name: "recap", text: "Résume ce texte :\n$ARGUMENTS" });
    expect(promptRequest("enregistrer trad Traduis $1")).toEqual({ kind: "save", name: "trad", text: "Traduis $1" });
    expect(promptRequest("delete recap")).toEqual({ kind: "delete", name: "recap" });
    expect(promptRequest("supprimer Recap")).toEqual({ kind: "delete", name: "recap" });
  });

  it("refuses what it does not understand instead of guessing", () => {
    expect(promptRequest("save recap")).toEqual({ kind: "invalid" });
    expect(promptRequest("save")).toEqual({ kind: "invalid" });
    expect(promptRequest("delete")).toEqual({ kind: "invalid" });
    expect(promptRequest("delete a b")).toEqual({ kind: "invalid" });
    expect(promptRequest("frobnicate recap")).toEqual({ kind: "invalid" });
  });

  it("knows the names the server accepts and those a command of Lutin would hide", () => {
    expect(PROMPT_NAME.test("recap-5_a")).toBe(true);
    for (const bad of ["Recap", "-x", "a.b", "", "a".repeat(41), "with space"]) expect(PROMPT_NAME.test(bad)).toBe(false);
    for (const name of ["help", "web", "sante", "prompt", "model"]) expect(isCommandName(name)).toBe(true);
    expect(isCommandName("recap")).toBe(false);
  });

  it("is a command of the Chat, and a saved prompt is called like a command of a project", () => {
    expect(parse("/prompt save a texte")).toEqual({ kind: "command", command: "prompt", arg: "save a texte" });
    expect(suggest("/pro").map((s) => s.name)).toContain("prompt");
    expect(parse("/recap le budget", ["recap"])).toEqual({ kind: "project", name: "recap", arg: "le budget" });
  });
});
