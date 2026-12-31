import { describe, expect, it } from "vitest";
import { constellation, EXTENT, extentOf, pathToRoot } from "./constellation";
import { aboutTokens, decisionNodes, fileNodes, linksOf, NO_FILTER, onTheMap, pointedAt, rowsOf, type Decision, type MapKind } from "./map_items";
import type { MapNode } from "./project_map";

function node(id: string, level: MapNode["level"], parent: string, title = id, summary = "s"): MapNode {
  return { id, level, parent, title, summary, sources: [], model: "", updated: "2026-12-10T10:00:00", fresh: true };
}

const MAP = [
  node("project:p", "project", "", "Projet"),
  node("topic:p:a", "topic", "project:p", "Pompe"),
  node("conv:1", "conversation", "topic:p:a", "Réglage", "La pompe est réglée à trois bars"),
  node("conv:2", "conversation", "topic:p:a", "Fuite"),
  node("part:1:0", "part", "conv:1"),
];
const decision = (id: string, more: Partial<Decision> = {}): Decision => ({ id, text: "Décision " + id, date: "2026-12-12", source: {}, ...more });
const DECISIONS = decisionNodes(
  "p",
  [decision("new", { source: { conversation: "1", first: 0, last: 1 }, replaces: "old" }), decision("hand")],
  [decision("old", { replaced_by: "new", replaced_on: "2026-12-13" })],
  [
    { id: "gone", kind: "decision", text: "Révoquée", updated_at: "2026-12-14T08:00:00" },
    { id: "old", kind: "decision", text: "Décision old", updated_at: "2026-12-13T08:00:00" },
    { id: "note", kind: "fact", text: "Une note", updated_at: "2026-12-14T08:00:00" },
  ],
  MAP,
);
const ALL = [...MAP, ...DECISIONS];
const at = (id: string): MapNode => ALL.find((item) => item.id === id)!;
const past = { ...NO_FILTER, past: true };

describe("the decisions on the map", () => {
  it("hang from their conversation, from what replaced them, or from the project", () => {
    expect(DECISIONS.map((item) => [item.id, item.parent, item.decision?.state])).toEqual([
      ["decision:new", "conv:1", "current"],
      ["decision:hand", "project:p", "current"],
      ["decision:old", "decision:new", "replaced"],
      ["decision:gone", "project:p", "revoked"],
    ]);
  });

  it("are cut in the title and whole in the text", () => {
    const [made] = decisionNodes("p", [decision("x", { text: "mot ".repeat(60).trim() })], [], [], []);
    expect(made.title.length).toBeLessThanOrEqual(70);
    expect(made.summary).toBe("mot ".repeat(60).trim());
  });
});

describe("the links of an element", () => {
  it("say how two elements are tied, both ways", () => {
    const links = (id: string) => linksOf(at(id), ALL).map((link) => [link.type, link.node.id]);
    expect(links("conv:1")).toEqual([
      ["part_of", "topic:p:a"],
      ["decides", "decision:new"],
      ["contains", "part:1:0"],
    ]);
    expect(links("decision:new")).toEqual([
      ["decided_in", "conv:1"],
      ["replaces", "decision:old"],
    ]);
    expect(links("decision:old")).toEqual([["replaced_by", "decision:new"]]);
    expect(links("decision:hand")).toEqual([["part_of", "project:p"]]);
  });
});

describe("the filters", () => {
  it("take kinds off the map, never the project; the past decisions come when asked", () => {
    const ids = (hidden: MapKind[], old = false) => onTheMap(ALL, { ...NO_FILTER, hidden: new Set(hidden), past: old }).map((item) => item.id);
    expect(ids(["part"])).toEqual(["project:p", "topic:p:a", "conv:1", "conv:2", "decision:new", "decision:hand"]);
    expect(ids(["topic", "conversation", "decision", "part"])).toEqual(["project:p"]);
    expect(ids(["part"], true)).toContain("decision:gone");
  });

  it("find words without their accents, in the title and in the text", () => {
    expect(pointedAt(ALL, NO_FILTER)).toBeNull();
    expect([...pointedAt(ALL, { ...NO_FILTER, words: "reglage" })!]).toEqual(["conv:1"]);
    expect([...pointedAt(ALL, { ...NO_FILTER, words: "TROIS pompe" })!]).toEqual(["conv:1"]);
    expect([...pointedAt(ALL, { ...NO_FILTER, words: "rien de tel" })!]).toEqual([]);
  });

  it("keep one element and what it is tied to; an element that is gone filters nothing", () => {
    expect([...pointedAt(ALL, { ...past, focus: "decision:new" })!].sort()).toEqual(["conv:1", "decision:new", "decision:old"]);
    expect(pointedAt(ALL, { ...NO_FILTER, focus: "conv:deleted" })).toBeNull();
  });

  it("give the rows of the list, sorted, with the number of links", () => {
    expect(rowsOf(ALL, NO_FILTER, "links", true)[0].node.id).toBe("topic:p:a");
    expect(rowsOf(ALL, NO_FILTER, "kind", false).map((row) => row.node.level)).toEqual(["project", "topic", "conversation", "conversation", "decision", "decision"]);
    expect(rowsOf(ALL, { ...NO_FILTER, words: "fuite" }, "title", false).map((row) => row.node.id)).toEqual(["conv:2"]);
  });
});

describe("the decisions in the drawing", () => {
  const { stars, links } = constellation(onTheMap(ALL, past), "Projet");
  const star = (id: string) => stars.find((item) => item.id === id)!;
  const far = (id: string): number => Math.hypot(star(id).x, star(id).y);

  it("each has its place: beyond its conversation, beyond what replaced it, or near the centre", () => {
    expect(stars.filter((item) => item.level === "decision")).toHaveLength(4);
    expect(far("decision:new")).toBeGreaterThan(far("conv:1"));
    expect(far("decision:old")).toBeGreaterThan(far("decision:new"));
    expect(far("decision:hand")).toBeLessThan(far("topic:p:a"));
    expect(links).toContainEqual({ from: "decision:new", to: "decision:old", type: "replaces" });
    expect([...pathToRoot(stars, "decision:old")]).toEqual(["decision:old", "decision:new", "conv:1", "topic:p:a", "project:p"]);
  });

  it("no two stars on top of each other, with many decisions", () => {
    const many = decisionNodes("p", Array.from({ length: 40 }, (_, i) => decision("d" + i, { source: i % 4 ? { conversation: String(1 + (i % 2)) } : {} })), [], [], MAP);
    const drawn = constellation([...MAP, ...many], "Projet").stars;
    for (const a of drawn) for (const b of drawn) if (a.id < b.id) expect(Math.hypot(a.x - b.x, a.y - b.y), a.id + " " + b.id).toBeGreaterThan(a.r + b.r);
  });

  it("a hundred that come from no conversation lie apart too, and the frame holds them all", () => {
    const many = decisionNodes("p", Array.from({ length: 100 }, (_, i) => decision("d" + i)), [], [], MAP);
    const drawn = constellation([...MAP, ...many], "Projet").stars;
    for (const a of drawn) for (const b of drawn) if (a.id < b.id && Math.hypot(a.x - b.x, a.y - b.y) <= a.r + b.r) expect([a.id, b.id]).toEqual([]);
    expect(extentOf(drawn)).toBeGreaterThanOrEqual(Math.max(...drawn.map((one) => Math.hypot(one.x, one.y) + one.r)));
    expect(extentOf(constellation(MAP, "Projet").stars)).toBe(EXTENT);
  });

  it("stay on the map when their conversation is hidden", () => {
    const hidden = onTheMap(ALL, { ...NO_FILTER, hidden: new Set<MapKind>(["conversation", "part"]) });
    expect(constellation(hidden, "Projet").stars.filter((item) => item.level === "decision")).toHaveLength(2);
  });
});

describe("the changed files on the map", () => {
  const files = fileNodes(
    "p",
    [
      { path: "src/pompe.py", date: 1_765_000_000, changed_by: [{ conversation: "9", date: 3 }, { conversation: "2", date: 2 }, { conversation: "1", date: 1 }] },
      { path: "notes.md", date: 0, changed_by: [{ conversation: "9", date: 0 }] },
    ],
    MAP,
  );
  const all = [...ALL, ...files];

  it("hang from the last conversation the map has, else from the project", () => {
    expect(files.map((item) => [item.id, item.title, item.parent])).toEqual([
      ["file:src/pompe.py", "pompe.py", "conv:2"],
      ["file:notes.md", "notes.md", "project:p"],
    ]);
    expect(files[1].updated).toBe("");
    const late = new Date(2026, 5, 10, 0, 30); // half past midnight here, whatever the machine's zone
    const [file] = fileNodes("p", [{ path: "a", date: late.getTime() / 1000, changed_by: [] }], MAP);
    expect(file.updated).toBe("2026-06-10T00:30:00");
  });

  it("are tied to every conversation that changed them, both ways", () => {
    expect(linksOf(files[0], all).map((link) => [link.type, link.node.id])).toEqual([["changed_in", "conv:2"], ["changed_in", "conv:1"]]);
    expect(linksOf(files[1], all).map((link) => [link.type, link.node.id])).toEqual([["part_of", "project:p"]]);
    expect(linksOf(all.find((item) => item.id === "conv:1")!, all).map((link) => link.type)).toContain("changes");
  });

  it("are off the map until they are asked for, then drawn beyond their conversation with a line to each", () => {
    expect(onTheMap(all, NO_FILTER).some((item) => item.level === "file")).toBe(false);
    const { stars, links } = constellation(onTheMap(all, { ...NO_FILTER, hidden: new Set<MapKind>() }), "Projet");
    const far = (id: string): number => { const star = stars.find((item) => item.id === id)!; return Math.hypot(star.x, star.y); };
    expect(far("file:src/pompe.py")).toBeGreaterThan(far("conv:2"));
    expect(links.filter((link) => link.to === "file:src/pompe.py").map((link) => link.from)).toEqual(["conv:2", "conv:1"]);
  });

  it("do not lie on top of each other, however many", () => {
    const many = fileNodes("p", Array.from({ length: 400 }, (_, i) => ({ path: `src/f${i}.py`, date: i, changed_by: [{ conversation: String(i % 3 ? 1 + (i % 2) : 9), date: i }] })), MAP);
    const drawn = constellation([...ALL, ...many], "Projet").stars;
    expect(drawn.filter((item) => item.level === "file")).toHaveLength(400);
    for (const a of drawn) for (const b of drawn) if (a.id < b.id && Math.hypot(a.x - b.x, a.y - b.y) <= a.r + b.r) expect([a.id, b.id]).toEqual([]);
  });
});

it("a token is about four characters", () => expect(aboutTokens("12345")).toBe(2));
