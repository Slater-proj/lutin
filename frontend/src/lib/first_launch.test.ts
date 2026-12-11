import { describe, expect, it } from "vitest";
import { celebrated, firstAnswer, ringTurns, share, WELCOME, welcomeStep } from "./first_launch";

const memory = (): Storage => {
  const kept = new Map<string, string>();
  return { getItem: (key: string) => kept.get(key) ?? null, setItem: (key: string, value: string) => void kept.set(key, value) } as Storage;
};

describe("first launch", () => {
  it("goes through the three screens of the welcome, never past them", () => {
    expect(WELCOME).toEqual(["here", "asks", "choose"]);
    expect(welcomeStep("here", 1)).toBe("asks");
    expect(welcomeStep("choose", 1)).toBe("choose");
    expect(welcomeStep("here", -1)).toBe("here");
    expect(welcomeStep("choose", -1)).toBe("asks");
  });

  it("knows a share only with a total", () => {
    expect(share(5, 10)).toBe(0.5);
    expect(share(15, 10)).toBe(1);
    expect(share(5, 0)).toBeNull();
    expect(share(null, 10)).toBeNull();
    expect(share(Number.NaN, 10)).toBeNull();
  });

  it("turns the right half of the ring first, then the left one", () => {
    expect(ringTurns(0)).toEqual({ right: 0, left: 0 });
    expect(ringTurns(0.25)).toEqual({ right: 90, left: 0 });
    expect(ringTurns(0.75)).toEqual({ right: 180, left: 90 });
    expect(ringTurns(2)).toEqual({ right: 180, left: 180 });
  });

  it("celebrates the first answer of the first conversation, once", () => {
    const storage = memory();
    expect(firstAnswer(1, 0, storage)).toBe(true);
    expect(firstAnswer(1, 1, storage)).toBe(false); // a second answer
    expect(firstAnswer(3, 0, storage)).toBe(false); // a Lutin already used
    celebrated(storage);
    expect(firstAnswer(1, 0, storage)).toBe(false);
  });

  it("never celebrates when the browser keeps nothing", () => {
    const refusing = { getItem: () => { throw new Error("refused"); } } as unknown as Storage;
    expect(firstAnswer(1, 0, refusing)).toBe(false);
    expect(firstAnswer(1, 0, null)).toBe(true);
  });
});
