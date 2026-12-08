import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { batched } from "./frame_batch";

describe("the events of a stream, applied once per frame", () => {
  let frames: (() => void)[];
  beforeEach(() => {
    frames = [];
    vi.useFakeTimers();
    vi.stubGlobal("requestAnimationFrame", (callback: () => void) => void frames.push(callback));
  });
  afterEach(() => {
    vi.useRealTimers();
    vi.unstubAllGlobals();
  });

  it("applies the pieces that came between two frames in one call, in order", () => {
    const calls: number[][] = [];
    const batch = batched<number>((events) => calls.push(events));
    batch.push(1);
    batch.push(2);
    batch.push(3);
    expect(calls).toEqual([]);
    frames.shift()!();
    expect(calls).toEqual([[1, 2, 3]]);
    batch.push(4);
    frames.shift()!();
    expect(calls).toEqual([[1, 2, 3], [4]]);
  });

  it("applies them anyway when no frame comes (a page that is hidden), and only once", () => {
    const calls: number[][] = [];
    const batch = batched<number>((events) => calls.push(events));
    batch.push(1);
    vi.advanceTimersByTime(300);
    expect(calls).toEqual([[1]]);
    frames.shift()!(); // the frame that comes late finds nothing left
    expect(calls).toEqual([[1]]);
  });

  it("leaves nothing behind when flushed at the end of the stream", () => {
    const calls: number[][] = [];
    const batch = batched<number>((events) => calls.push(events));
    batch.push(1);
    batch.push(2);
    batch.flush();
    expect(calls).toEqual([[1, 2]]);
    batch.flush();
    expect(calls).toEqual([[1, 2]]);
    frames.shift()!();
    vi.advanceTimersByTime(1000);
    expect(calls).toEqual([[1, 2]]);
  });
});
