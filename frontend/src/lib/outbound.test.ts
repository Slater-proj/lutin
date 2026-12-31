import { describe, expect, it } from "vitest";
import { countByPlace, dots, filtered, NO_FILTER, projectsOf, RADIUS, readable, type SendEntry } from "./outbound";

const NOW = Date.parse("2026-12-23T12:00:00Z");
const entry = (over: Partial<SendEntry>): SendEntry => ({ id: "a", at: "2026-12-23T12:00:00Z", kind: "model", place: "internet", service: "Cloud", status: "done", text: true, ...over });

describe("the entries of the log", () => {
  const all = [entry({ project: "p2", project_name: "Zoo" }), entry({ project: "p1", project_name: "Ark", place: "paired_machine" }), entry({ kind: "search", project: undefined })];

  it("are filtered by place, kind and project, no project included", () => {
    expect(filtered(all, NO_FILTER)).toHaveLength(3);
    expect(filtered(all, { ...NO_FILTER, place: "paired_machine" })).toEqual([all[1]]);
    expect(filtered(all, { ...NO_FILTER, project: "-" })).toEqual([all[2]]);
    expect(filtered(all, { place: "internet", kind: "model", project: "p1" })).toEqual([]);
  });

  it("are counted by place and give their projects, none first", () => {
    expect(countByPlace(all)).toEqual({ paired_machine: 1, local_network: 0, internet: 2 });
    expect(projectsOf(all).map((project) => project.id)).toEqual(["-", "p1", "p2"]);
  });
});

describe("the rings", () => {
  it("put now at the top and half the period at the bottom, on the ring of the place", () => {
    const [now, half] = dots([entry({}), entry({ id: "b", at: "2026-12-08T12:00:00Z", place: "paired_machine" })], NOW);
    expect(now.x).toBe(0);
    expect(now.y).toBeCloseTo(-RADIUS.internet + 6, 5);
    expect(half.y).toBeGreaterThan(RADIUS.paired_machine - 7);
  });

  it("leave out what is older than a turn, and stay bounded", () => {
    expect(dots([entry({ at: "2026-11-01T00:00:00Z" })], NOW)).toEqual([]);
    expect(dots(Array.from({ length: 900 }, (_, i) => entry({ id: String(i) })), NOW).length).toBeLessThan(300);
  });
});

describe("the text that left", () => {
  it("is read as messages, with the parts, the calls and the pictures", () => {
    const body = { messages: [{ role: "system", content: "Be brief." }, { role: "user", content: [{ type: "text", text: "Look" }], images: ["[picture: 12 characters]"] }, { role: "assistant", tool_calls: [{ name: "read" }] }] };
    const said = readable(JSON.stringify(body));
    expect(said?.map((message) => message.role)).toEqual(["system", "user", "assistant"]);
    expect(said?.[1].text).toBe("Look\n\n[picture: 12 characters]");
    expect(said?.[2].text).toContain("read");
  });

  it("shows the instructions and the tools a provider takes apart from the messages: they left too", () => {
    const body = { system: [{ type: "text", text: "Be brief" }], tools: [{ name: "read_file" }, { type: "function", function: { name: "web" } }], messages: [{ role: "user", content: [{ type: "text", text: "Hi" }] }] };
    expect(readable(JSON.stringify(body))).toEqual([{ role: "system", text: "Be brief" }, { role: "tools", text: "read_file, web" }, { role: "user", text: "Hi" }]);
  });

  it("is left as it is when it holds no message or is damaged", () => {
    expect(readable('{"input": ["a"]}')).toBeNull();
    expect(readable("{half")).toBeNull();
  });
});
