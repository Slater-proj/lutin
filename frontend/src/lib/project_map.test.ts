import { describe, expect, it } from "vitest";
import { buildTree, conversationOf, rangeOf, type MapNode } from "./project_map";

function node(id: string, level: MapNode["level"], parent: string, more: Partial<MapNode> = {}): MapNode {
  return { id, level, parent, title: id, summary: "", sources: [], model: "", updated: "2026-12-10T10:00:00", fresh: true, ...more };
}

describe("the tree of a project's map", () => {
  it("nests the nodes under their parent: project, topics, conversations, parts in their order", () => {
    const roots = buildTree([
      node("part:c1:2", "part", "conv:c1"),
      node("topic:p:pompe", "topic", "project:p"),
      node("conv:c1", "conversation", "topic:p:pompe"),
      node("part:c1:0", "part", "conv:c1"),
      node("project:p", "project", ""),
      node("part:c1:10", "part", "conv:c1"),
    ]);
    expect(roots.map((root) => root.node.id)).toEqual(["project:p"]);
    const conversation = roots[0].children[0].children[0];
    expect(conversation.node.id).toBe("conv:c1");
    expect(conversation.children.map((child) => child.node.id)).toEqual(["part:c1:0", "part:c1:2", "part:c1:10"]);
  });

  it("keeps a node whose parent is not there yet at the root", () => {
    const roots = buildTree([node("conv:c2", "conversation", "topic:p:new"), node("project:p", "project", "")]);
    expect(roots.map((root) => root.node.id)).toEqual(["project:p", "conv:c2"]);
  });

  it("says which conversation and which messages a node comes from", () => {
    const part = node("part:c1:0", "part", "conv:c1", { sources: [{ conversation: "c1", first: 0, last: 13 }] });
    expect(conversationOf(part)).toBe("c1");
    expect(rangeOf(part)).toEqual([0, 13]);
    const topic = node("topic:p:pompe", "topic", "project:p", { sources: [{ conversation: "c1" }, { conversation: "c2" }] });
    expect(conversationOf(topic)).toBe("");
    expect(rangeOf(topic)).toBeNull();
    const alone = node("topic:p:moteur", "topic", "project:p", { sources: [{ conversation: "c3" }] });
    expect(conversationOf(alone)).toBe(""); // a topic opens its conversations below it, never one link
  });
});
