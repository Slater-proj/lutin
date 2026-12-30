import { describe, expect, it } from "vitest";
import { conversationLines, titled } from "./conversation_menu";
import type { ConversationSummary } from "./types";

const labels = (lines: ReturnType<typeof conversationLines>): string[] => lines.map((line) => ("label" in line ? line.label : "—"));
const nothing = (): void => undefined;

describe("the menu of a conversation", () => {
  it("offers only what can be done from where it is listed", () => {
    expect(labels(conversationLines(false, false, { open: nothing })).length).toBe(1);
    expect(labels(conversationLines(false, false, { open: nothing, rename: nothing, exportAs: nothing, remove: nothing })).filter((label) => label === "—").length).toBe(2);
  });

  it("waits for the end of an answer before it changes the conversation", () => {
    const lines = conversationLines(true, true, { open: nothing, rename: nothing, pin: nothing, remove: nothing });
    expect(lines.map((line) => "disabled" in line && !!line.disabled)).toEqual([false, true, true, false, true]);
  });

  it("finds a title whatever its accents", () => {
    const listed = [{ id: "a", title: "Été à Paris" }, { id: "b", title: "Flipper" }] as ConversationSummary[];
    expect(titled(listed, "ete paris").map((entry) => entry.id)).toEqual(["a"]);
    expect(titled(listed, " ").length).toBe(2);
  });
});
