import { describe, expect, it } from "vitest";
import { constellation, EXTENT, freshlyWritten, glide, labelAt, panned, pathToRoot, zoomed, ZOOM_MAX, ZOOM_MIN } from "./constellation";
import type { MapNode } from "./project_map";

function node(id: string, level: MapNode["level"], parent: string, more: Partial<MapNode> = {}): MapNode {
  return { id, level, parent, title: id, summary: "s", sources: [], model: "", updated: "2026-12-10 10:00", fresh: true, ...more };
}

const MAP = [
  node("project:p", "project", ""),
  node("topic:p:a", "topic", "project:p", { title: "Alpha" }),
  node("topic:p:b", "topic", "project:p", { title: "Bêta" }),
  node("conv:1", "conversation", "topic:p:a"),
  node("conv:2", "conversation", "topic:p:a"),
  node("conv:3", "conversation", "topic:p:b"),
  node("conv:4", "conversation", "project:p"), // no topic yet
  node("part:1:0", "part", "conv:1"),
];

const distance = (x: number, y: number): number => Math.round(Math.hypot(x, y));

describe("the constellation of a project's map", () => {
  it("puts the project at the centre, its topics around, its conversations at the edge, and no part", () => {
    const { stars, links } = constellation(MAP, "Projet");
    expect(stars.map((star) => star.id)).toEqual(["project:p", "topic:p:a", "conv:1", "conv:2", "topic:p:b", "conv:3", "conv:4"]);
    const at = (id: string) => stars.find((star) => star.id === id)!;
    expect([at("project:p").x, at("project:p").y]).toEqual([0, 0]);
    expect(distance(at("topic:p:a").x, at("topic:p:a").y)).toBe(200);
    for (const id of ["conv:1", "conv:2", "conv:3", "conv:4"]) expect(distance(at(id).x, at(id).y)).toBe(380);
    expect(at("conv:4").parent).toBe("project:p"); // a conversation of no topic hangs from the project
    expect(links).toContainEqual({ from: "topic:p:a", to: "conv:1" });
    expect(links).toHaveLength(6);
  });

  it("gives each topic a sector as wide as its conversations, the first one at the top", () => {
    const { stars } = constellation(MAP, "Projet");
    const angle = (id: string) => {
      const star = stars.find((s) => s.id === id)!;
      return Math.atan2(star.y, star.x);
    };
    const quarter = (2 * Math.PI) / 4; // four conversations in all: Alpha has two, Bêta one, the loose one one
    expect(angle("topic:p:a")).toBeCloseTo(-Math.PI / 2 + quarter, 5);
    expect(angle("conv:1")).toBeLessThan(angle("conv:2"));
  });

  it("draws a centre for a project whose own summary is not written yet, and keeps every star inside the frame", () => {
    const many = [node("topic:p:a", "topic", "project:p"), ...Array.from({ length: 120 }, (_, n) => node("conv:" + n, "conversation", "topic:p:a"))];
    const { stars } = constellation(many, "Mon projet");
    expect(stars[0]).toMatchObject({ id: "project:", title: "Mon projet", node: null });
    const edge = stars.filter((star) => star.level === "conversation");
    expect(edge).toHaveLength(120);
    const spots = new Set(edge.map((star) => Math.round(star.x) + "," + Math.round(star.y)));
    expect(spots.size).toBe(120); // never two on one spot
    for (const star of stars) expect(Math.abs(star.x) <= EXTENT * 1.5 && Math.abs(star.y) <= EXTENT * 1.5).toBe(true);
  });

  it("is the same drawing for the same nodes, in whatever order they come", () => {
    expect(constellation([...MAP].reverse(), "Projet")).toEqual(constellation(MAP, "Projet"));
  });

  it("lights the path from a star to the centre", () => {
    const { stars } = constellation(MAP, "Projet");
    expect([...pathToRoot(stars, "conv:2")]).toEqual(["conv:2", "topic:p:a", "project:p"]);
    expect([...pathToRoot(stars, "project:p")]).toEqual(["project:p"]);
    expect(pathToRoot(stars, "nope").size).toBe(0);
  });

  it("blooms only what was written since the last reading, never at the first", () => {
    expect(freshlyWritten(null, MAP).size).toBe(0);
    const before = new Map(MAP.map((n) => [n.id, n.updated]));
    const after = [...MAP.slice(0, 3), { ...MAP[3], updated: "2026-12-11 09:00" }, node("conv:9", "conversation", "topic:p:b"), node("conv:8", "conversation", "topic:p:b", { summary: "" })];
    expect([...freshlyWritten(before, after)]).toEqual(["conv:1", "conv:9"]); // an empty summary is not written yet
  });

  it("zooms within bounds around a point, and pans without losing the drawing", () => {
    expect(zoomed({ k: 1, x: 0, y: 0 }, 100).k).toBe(ZOOM_MAX);
    expect(zoomed({ k: 1, x: 0, y: 0 }, 0.01).k).toBe(ZOOM_MIN);
    const around = zoomed({ k: 1, x: 0, y: 0 }, 2, 100, 50);
    expect(around).toEqual({ k: 2, x: -100, y: -50 }); // the point under the pointer stays where it was
    expect(panned({ k: 1, x: 0, y: 0 }, 10_000, -10_000)).toEqual({ k: 1, x: EXTENT, y: -EXTENT });
    expect(glide(2, 320)).toBe(320);
  });
});

it("a name at the edge is written away from the centre, the others under their star", () => {
  const { stars } = constellation(MAP, "Projet");
  for (const star of stars) {
    const label = labelAt(star);
    if (star.level !== "conversation") expect(label.anchor).toBe("middle");
    else if (label.anchor !== "middle") expect(label.anchor).toBe(star.x > 0 ? "start" : "end");
  }
});
