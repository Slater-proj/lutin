// @vitest-environment node
import { afterEach, describe, expect, it, vi } from "vitest";

type Waiting = { give: (titles: string[]) => void; fail: () => void };
const readings: Waiting[] = [];

vi.mock("./api", () => ({
  api: (_method: string, path: string) =>
    path === "/conversations"
      ? new Promise((resolve, reject) =>
          readings.push({
            give: (titles) => resolve({ conversations: titles.map((title) => ({ id: title, title, updated_at: "" })) }),
            fail: () => reject(new Error("no answer")),
          }),
        )
      : Promise.resolve({ conversations: [] }),
}));
vi.mock("./marks", () => ({ readSeen: () => ({}), markSeen: () => ({}) }));

const { createListing } = await import("./chat_listing.svelte");

afterEach(() => void readings.splice(0));

describe("the readings of the conversation list", () => {
  it("drops the one that comes after a later one", async () => {
    const listing = createListing();
    const first = listing.loadList();
    const second = listing.loadList();
    readings[1]!.give(["New title"]);
    await second;
    readings[0]!.give(["Old title"]);
    await first;
    expect(listing.conversations.map((entry) => entry.title)).toEqual(["New title"]);
  });

  it("reads the list again for an answer written in a conversation it does not hold, once", async () => {
    const listing = createListing();
    const first = listing.loadList();
    expect(listing.state).toBe("reading");
    readings[0]!.give(["Hello"]);
    await first;
    expect(listing.state).toBe("read");
    void listing.followTurns({ active_turns: ["Hello"], pending_approvals: [] });
    expect(readings.length).toBe(1); // it is in the list
    void listing.followTurns({ active_turns: ["Hello", "Made since"], pending_approvals: [] });
    expect(readings.length).toBe(2);
    void listing.followTurns({ active_turns: ["Hello", "Made since"], pending_approvals: [] });
    expect(readings.length).toBe(2); // a temporary chat is never listed: it is not asked for again and again
  });

  it("says that nothing is known when the first reading failed, and reads again", async () => {
    const listing = createListing();
    const first = listing.loadList().catch(() => "failed");
    readings[0]!.fail();
    expect(await first).toBe("failed");
    expect(listing.state).toBe("failed");
    const again = listing.followTurns({ active_turns: [], pending_approvals: [] });
    readings[1]!.give(["Hello"]);
    await again;
    expect(listing.state).toBe("read");
  });

  it("shows the one that comes while a later one is on its way, and keeps it if that one fails", async () => {
    const listing = createListing();
    const first = listing.loadList();
    const second = listing.loadList();
    readings[0]!.give(["Hello"]);
    await first;
    expect(listing.conversations.map((entry) => entry.title)).toEqual(["Hello"]);
    readings[1]!.fail();
    await expect(second).rejects.toThrow();
    expect(listing.conversations.map((entry) => entry.title)).toEqual(["Hello"]);
  });
});
