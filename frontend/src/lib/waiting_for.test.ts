import { describe, expect, it } from "vitest";
import { catalogue } from "./messages.all";
import type { TurnState } from "./types";
import { holders, waitingFor } from "./waiting_for";

const turn = (conversation: string, extra: Partial<TurnState> = {}): TurnState => ({ conversation, state: "running", phase: "model", step: 0, detail: "", elapsed_s: 1, idle_s: 0, holder: "conversation", name: "Un titre", ...extra });

describe("holders", () => {
  it("leaves out this page's own turn and what does not use the engine", () => {
    const turns = [turn("own"), turn("a"), turn("b", { state: "waiting_approval" }), turn("c", { phase: "tool" }), turn("d", { state: "cancelled" }), turn("e", { state: "stalled", phase: "context" })];
    expect(holders(turns, "own").map((one) => one.conversation)).toEqual(["a", "e"]);
  });

  it("is empty when the server says nothing", () => {
    expect(holders(undefined, "x")).toEqual([]);
  });
});

describe("waitingFor", () => {
  it("names the conversation that answers first, with a link that opens it", () => {
    expect(waitingFor([turn("own"), turn("0123abcd", { name: "Ma question" })], "own")).toEqual({ key: "chat.waits.conversation", name: "Ma question", more: 0, href: "#/chat/0123abcd", link: "chat.waits.open_conversation" });
  });

  it("names a scheduled task or a mission and counts the others", () => {
    expect(waitingFor([turn("t", { holder: "task", name: "Revue" }), turn("u")], null)).toMatchObject({ key: "chat.waits.task", name: "Revue", more: 1, href: "#/agents" });
    expect(waitingFor([turn("m", { holder: "mission", name: "Ranger" })], null)).toMatchObject({ key: "chat.waits.mission", name: "Ranger", more: 0 });
  });

  it("says nothing when nothing holds the engine", () => {
    expect(waitingFor([turn("own")], "own")).toBeNull();
    expect(waitingFor([], null)).toBeNull();
  });

  it("uses texts that exist in both languages", () => {
    for (const key of ["chat.waits.conversation", "chat.waits.task", "chat.waits.mission", "chat.waits.more", "chat.waits.open_conversation", "chat.waits.open_task", "chat.waits.open_mission"]) {
      expect(Object.keys(catalogue.en)).toContain(key);
      expect(Object.keys(catalogue.fr)).toContain(key);
    }
  });
});
