import { describe, expect, it } from "vitest";
import { forkPoint } from "./fork";
import type { Item } from "./turn";

const user = (index: number): Item => ({ role: "user", text: "q", index, images: [], files: [] });
const answer = (): Item => ({ role: "assistant", blocks: [{ kind: "text", text: "a" }] });

describe("where a conversation is forked", () => {
  // stored messages: 0 user, 1 assistant (call), 2 tool, 3 assistant, 4 user, 5 assistant
  const items: Item[] = [user(0), answer(), user(4), answer()];

  it("keeps the whole answer, up to the message before the next request", () => {
    expect(forkPoint(items, 1)).toBe(3);
  });

  it("copies to the end for the last answer", () => {
    expect(forkPoint(items, 3)).toBeNull();
  });
});
