import { describe, expect, it } from "vitest";
import { inOrder, lasted, LEAST, markLabel, marks, placed, ROWS, rowsOf, type Block, type Lane } from "./timeline";

const block = (start: number, end: number, more: Partial<Block> = {}): Block => ({ start, end, state: "done", title: "", conversation: "", ...more });
const lane = (blocks: Block[], id: Lane["id"] = "answers"): Lane => ({ id, blocks, more: 0 });

describe("where a block goes", () => {
  it("in percent of the time shown, cut at its edges, never too thin to be pointed at", () => {
    const [cut, moment, last] = placed(lane([block(-50, 100), block(500, 500), block(1000, 1000)]), 0, 1000);
    expect([cut.left, cut.width]).toEqual([0, 10]);
    expect([moment.left, moment.width]).toEqual([50, LEAST]);
    expect(last.left + last.width).toBeCloseTo(100);
  });

  it("two at the same time are on two rows, the next one back on the first, and no more rows than there are", () => {
    const list = placed(lane([block(0, 100), block(50, 200), block(300, 400)]), 0, 1000);
    expect(list.map((one) => one.row)).toEqual([0, 1, 0]);
    expect(rowsOf(list)).toBe(2);
    const many = placed(lane(Array.from({ length: 12 }, () => block(0, 900))), 0, 1000);
    expect(rowsOf(many)).toBe(ROWS);
    expect(rowsOf([])).toBe(1);
  });
});

it("a block keeps its name when the oldest ones leave, and two of the same moment have two", () => {
  const all = lane([block(1, 2, { conversation: "a" }), block(5, 6, { conversation: "b" }), block(5, 6, { conversation: "c" }), block(5, 6, { conversation: "c" })]);
  const keys = placed(all, 0, 10).map((one) => one.key);
  expect(new Set(keys).size).toBe(4);
  expect(placed(lane(all.blocks.slice(1)), 0, 10).map((one) => one.key)).toEqual(keys.slice(1));
  expect(inOrder({ from: 0, to: 10, lanes: [all] }).map((line) => line.key).sort()).toEqual([...keys].sort());
});

describe("the axis", () => {
  it("stays on midnight the week the clock changes", () => {
    const change = 1_774_746_000; // 29 March 2026, 01:00 UTC: Paris goes from +1 to +2
    const paris = (at: number): number => (at < change ? 3600 : 7200);
    const found = marks(change - 3 * 86400, change + 4 * 86400, 168, paris);
    expect(found.length).toBeGreaterThanOrEqual(6);
    expect(found.every((mark) => (mark.at + paris(mark.at)) % 86400 === 0)).toBe(true);
    const back = (at: number): number => (at < change ? 7200 : 3600);
    expect(marks(change - 3 * 86400, change + 4 * 86400, 168, back).every((mark) => (mark.at + back(mark.at)) % 86400 === 0)).toBe(true);
    const hours = marks(change - 3 * 3600, change + 3 * 3600, 6, paris).map((mark) => mark.at);
    expect(new Set(hours).size).toBe(hours.length);
  });

  it("marks round hours of the person's clock", () => {
    const from = 1_766_600_000; // 18:13:20 UTC
    const found = marks(from, from + 24 * 3600, 24, () => 3600);
    expect(found.every((mark) => (mark.at + 3600) % (3 * 3600) === 0)).toBe(true);
    expect(found.length).toBeGreaterThanOrEqual(7);
    expect(marks(from, from + 168 * 3600, 168, () => 0).every((mark) => mark.at % 86400 === 0)).toBe(true);
  });

  it("says the hour, or the day for a week", () => {
    expect(markLabel(1_766_600_000, 24, "fr")).toMatch(/^\d\d:\d\d$/);
    expect(markLabel(1_766_600_000, 168, "fr")).toMatch(/2[45]/);
  });
});

it("says how long", () => expect([0.4, 59, 90, 3599, 7500].map(lasted)).toEqual(["0 s", "59 s", "2 min", "1 h 00", "2 h 05"]));

it("lists everything, the latest first", () => {
  const view = { from: 0, to: 10, lanes: [lane([block(1, 2), block(5, 6)]), lane([block(3, 4)], "outside")] };
  expect(inOrder(view).map((line) => [line.lane, line.block.start])).toEqual([["answers", 5], ["outside", 3], ["answers", 1]]);
});
