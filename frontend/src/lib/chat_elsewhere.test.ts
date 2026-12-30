// @vitest-environment node
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { Conversation, Status, TurnEvent } from "./types";

let status: () => Promise<Partial<Status>>;
let follows: { say: (event: TurnEvent) => void; cut: () => void }[] = [];
vi.mock("./api", () => ({
  api: (_method: string, path: string) => (path === "/status" ? status() : Promise.resolve({ id: "c1", messages: [], title: "stored" })),
  followTurn: (_path: string, onEvent: (event: TurnEvent) => void) => new Promise((_, reject) => follows.push({ say: onEvent, cut: () => reject(new Error("cut")) })),
}));

const { createElsewhere } = await import("./chat_elsewhere.svelte");

const running = async (): Promise<Partial<Status>> => ({ active_turns: ["c1"], turns: [] });
const ended = async (): Promise<Partial<Status>> => ({ active_turns: [], turns: [] });
const away = async (): Promise<Partial<Status>> => Promise.reject(new Error("no network"));

describe("an answer written by another page", () => {
  let shown: Conversation[] = [];
  let here = false;
  const watching = createElsewhere({ conversationId: () => "c1", where: () => "", writingHere: () => here, show: (stored) => shown.push(stored), loadList: async () => undefined, onchanged: () => undefined });
  beforeEach(() => {
    vi.useFakeTimers();
    shown = [];
    here = false;
    follows = [];
  });
  afterEach(() => {
    watching.stopWatching();
    vi.useRealTimers();
  });

  it("is still being written when one question to the server is lost", async () => {
    status = running;
    await watching.watch("c1");
    follows[0]!.say({ type: "text", text: "Hello" } as unknown as TurnEvent);
    status = away;
    await vi.advanceTimersByTimeAsync(4100);
    expect(watching.elsewhere).toBe(true);
    expect(watching.rejoined?.blocks.length).toBe(1);
    expect(shown).toEqual([]);
    status = ended;
    await vi.advanceTimersByTimeAsync(2100);
    expect(watching.elsewhere).toBe(false);
    expect(shown.length).toBe(1);
  });

  it("is not glued to the one before it, when it was joined as that one ended", async () => {
    status = running;
    await watching.watch("c1");
    follows[0]!.say({ type: "text", text: "First" } as unknown as TurnEvent);
    follows[0]!.say({ type: "end", conversation: { id: "c1", title: "" } } as TurnEvent);
    follows[0]!.say({ type: "text", text: "Second" } as unknown as TurnEvent);
    expect(JSON.stringify(watching.rejoined?.blocks)).toContain("Second");
    expect(JSON.stringify(watching.rejoined?.blocks)).not.toContain("First");
  });

  it("is not followed when this page has sent it meanwhile", async () => {
    let answer: (value: Partial<Status>) => void = () => undefined;
    status = () => new Promise((resolve) => (answer = resolve));
    const asked = watching.watch("c1");
    here = true;
    answer(await running());
    await asked;
    expect([follows.length, watching.elsewhere]).toEqual([0, false]);
  });

  it("is followed again when its stream was lost with the network", async () => {
    status = running;
    await watching.watch("c1");
    follows[0]!.cut();
    status = away;
    await vi.advanceTimersByTimeAsync(2100);
    expect(follows.length).toBe(1);
    status = running;
    await vi.advanceTimersByTimeAsync(4100);
    expect(follows.length).toBe(2);
  });

  it("is found later when the server could not be asked at the opening", async () => {
    status = away;
    await watching.watch("c1");
    expect(watching.elsewhere).toBe(false);
    status = running;
    await vi.advanceTimersByTimeAsync(2100);
    expect(watching.elsewhere).toBe(true);
    status = ended;
    await vi.advanceTimersByTimeAsync(2100);
    expect(shown.length).toBe(1);
  });
});
