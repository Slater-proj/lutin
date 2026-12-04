import { describe, expect, it } from "vitest";
import { readResuming, rejoinCut, RETRY_WAITS_MS, seqGuard } from "./resume";
import type { TurnEvent } from "./types";

const ev = (seq: number, type = "text"): TurnEvent => ({ type, text: String(seq), seq }) as unknown as TurnEvent;
const end = (seq: number): TurnEvent => ({ type: "end", conversation: { id: "c", title: "" }, seq }) as unknown as TurnEvent;
const response = (events: TurnEvent[]): Response => ({ events }) as unknown as Response;
const lost = (): Error => new TypeError("network error");
const seqs = (got: TurnEvent[]): number[] => got.map((event) => (event as unknown as { seq: number }).seq);

/** A read that gives the events of its fake response, then fails when `cut` is set. */
function reader(cutAfter: Map<Response, boolean>) {
  return async (r: Response, onEvent: (event: TurnEvent) => void): Promise<void> => {
    for (const event of (r as unknown as { events: TurnEvent[] }).events) onEvent(event);
    if (cutAfter.get(r)) throw lost();
  };
}

describe("one event per seq", () => {
  it("drops what comes twice and remembers the end", () => {
    const got: TurnEvent[] = [];
    const guard = seqGuard((event) => got.push(event));
    for (const event of [ev(1), ev(2), ev(2), ev(1), ev(3), end(4)]) guard.accept(event);
    expect(seqs(got)).toEqual([1, 2, 3, 4]);
    expect([guard.last, guard.ended]).toEqual([4, true]);
  });

  it("lets an event without seq through (an older server)", () => {
    const got: TurnEvent[] = [];
    const guard = seqGuard((event) => got.push(event));
    guard.accept({ type: "text", text: "a" });
    guard.accept({ type: "text", text: "a" });
    expect(got.length).toBe(2);
  });
});

describe("a cut stream is taken up", () => {
  it("from its last seq, without missing or doubling anything", async () => {
    const first = response([ev(1, "start"), ev(2), ev(3)]);
    const rest = response([ev(3), ev(4), end(5)]); // the server may resend the one at the cut
    const cuts = new Map([[first, true]]);
    const asked: number[] = [];
    const got: TurnEvent[] = [];
    await readResuming({ open: async () => first, again: async (since) => (asked.push(since), rest), onEvent: (e) => got.push(e), read: reader(cuts), wait: async () => undefined });
    expect(asked).toEqual([3]);
    expect(seqs(got)).toEqual([1, 2, 3, 4, 5]);
  });

  it("also when the stream stops without error before its end", async () => {
    const asked: number[] = [];
    await readResuming({ open: async () => response([ev(1)]), again: async (since) => (asked.push(since), response([end(2)])), onEvent: () => undefined, read: reader(new Map()), wait: async () => undefined });
    expect(asked).toEqual([1]);
  });

  it("not when the end came", async () => {
    let asked = 0;
    await readResuming({ open: async () => response([ev(1), end(2)]), again: async () => (asked++, response([])), onEvent: () => undefined, read: reader(new Map()), wait: async () => undefined });
    expect(asked).toBe(0);
  });

  it("tries again while the server cannot be reached, then gives up with the error", async () => {
    const waits: number[] = [];
    let asked = 0;
    const first = response([ev(1)]);
    const attempt = readResuming({
      open: async () => first,
      again: async () => {
        asked++;
        throw Object.assign(new Error("unreachable"), { status: 0 });
      },
      onEvent: () => undefined,
      read: reader(new Map([[first, true]])),
      wait: async (ms) => void waits.push(ms),
    });
    await expect(attempt).rejects.toThrow("unreachable");
    expect([asked, waits]).toEqual([RETRY_WAITS_MS.length, RETRY_WAITS_MS]);
  });

  it("stops at a refusal of the server (the conversation was deleted)", async () => {
    let asked = 0;
    const first = response([ev(1)]);
    const attempt = readResuming({
      open: async () => first,
      again: async () => {
        asked++;
        throw Object.assign(new Error("not found"), { status: 404 });
      },
      onEvent: () => undefined,
      read: reader(new Map([[first, true]])),
      wait: async () => undefined,
    });
    await expect(attempt).rejects.toThrow("not found");
    expect(asked).toBe(1);
  });

  it("ends quietly when a take-up ends without error: the turn is over (a server restarted has nothing more)", async () => {
    let asked = 0;
    const first = response([ev(1)]);
    await readResuming({ open: async () => first, again: async () => (asked++, response([])), onEvent: () => undefined, read: reader(new Map([[first, true]])), wait: async () => undefined });
    expect(asked).toBe(1);
  });

  it("throws as before for a conversation of another machine (no take-up route)", async () => {
    const first = response([ev(1)]);
    await expect(readResuming({ open: async () => first, again: null, onEvent: () => undefined, read: reader(new Map([[first, true]])) })).rejects.toThrow("network error");
  });

  it("gives a refusal before the stream as it is", async () => {
    let asked = 0;
    const refused = Object.assign(new Error("turn_running"), { status: 409 });
    await expect(readResuming({ open: async () => Promise.reject(refused), again: async () => (asked++, response([])), onEvent: () => undefined })).rejects.toBe(refused);
    expect(asked).toBe(0);
  });
});

describe("a rejoined answer", () => {
  it("keeps what came before the turn and its question, and hides what the turn stored after it", () => {
    const stored = [{ role: "user" }, { role: "assistant" }, { role: "user" }, { role: "assistant" }, { role: "tool" }] as const;
    expect(rejoinCut([...stored], 2)).toBe(3);
  });

  it("keeps everything stored when the question of the turn is not stored yet", () => {
    expect(rejoinCut([{ role: "user" }, { role: "assistant" }], 2)).toBe(2);
  });

  it("keeps everything without a place from the server", () => {
    expect(rejoinCut([{ role: "user" }, { role: "assistant" }], undefined)).toBe(2);
    expect(rejoinCut([{ role: "user" }], 5)).toBe(1);
  });
});
