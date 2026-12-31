import { describe, expect, it } from "vitest";
import { queueOf, waitingCount } from "./approval_queue";
import { approvalOf } from "./turn";
import type { TurnState } from "./types";

const card = (id: string) => approvalOf({ id, title: "Run " + id, detail: "", diff: "" });
const turn = (conversation: string, more: Partial<TurnState>): TurnState => ({ conversation, state: "waiting_approval", phase: "tool", step: 1, detail: "", elapsed_s: 1, idle_s: 1, ...more });

describe("the queue of what waits for the person", () => {
  it("names who asks, in the order of the server", () => {
    const cards = new Map([["b", [card("2")]], ["a", [card("1"), card("3")]]]);
    const queue = queueOf(["a", "b"], cards, [turn("a", { name: "Devis", holder: "mission" })]);
    expect(queue.map((item) => [item.conversation, item.name, item.holder, item.approval.id])).toEqual([["a", "Devis", "mission", "1"], ["a", "Devis", "mission", "3"], ["b", "", "conversation", "2"]]);
  });

  it("counts a conversation whose cards are not read yet", () => {
    expect(waitingCount(["a", "b"], new Map([["a", [card("1"), card("3")]]]))).toBe(3);
    expect(waitingCount(["a"], new Map([["a", []]]))).toBe(1);
    expect(waitingCount([], new Map())).toBe(0);
  });
});
