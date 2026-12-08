import { describe, expect, it } from "vitest";
import { exportName, importBody, parseBundle, searchQuery, textsOf, wordOr, type Doctor } from "./memory_tools";

describe("textsOf", () => {
  it("finds the text of a memory named by the plan in the duplicates, the contradictions and the stale ones", () => {
    const diagnosis = {
      duplicates: [{ details: [{ id: "a", text: "Port 8080" }, { id: "b", text: "Port 8080." }] }],
      contradictions: [{ details: [{ id: "c", text: "Il est 3" }] }],
      stale: [{ memory: "d", text: "Until May" }],
    } as unknown as Doctor["diagnosis"];
    expect(textsOf(diagnosis)).toEqual({ a: "Port 8080", b: "Port 8080.", c: "Il est 3", d: "Until May" });
  });
});

describe("wordOr", () => {
  it("shows a value this version has no sentence for as the server wrote it", () => {
    expect(wordOr("mtools.why.", "never-heard-of")).toBe("never-heard-of");
    expect(wordOr("mtools.why.", "duplicate")).not.toBe("duplicate");
  });
});

describe("parseBundle", () => {
  it("accepts a JSON object and says why anything else is refused", () => {
    expect(parseBundle(' {"format": "x"} ')).toEqual({ text: '{"format": "x"}' });
    expect(parseBundle("  ")).toEqual({ error: "empty" });
    expect(parseBundle("{nope")).toEqual({ error: "not_json" });
    expect(parseBundle("[1]")).toEqual({ error: "not_object" });
    expect(parseBundle("null")).toEqual({ error: "not_object" });
    expect(parseBundle("12")).toEqual({ error: "not_object" });
  });
});

describe("searchQuery", () => {
  it("sends nothing without words, and only the filters that are filled in", () => {
    expect(searchQuery({ q: "  ", type: "user", since: "", until: "" })).toBe("");
    expect(searchQuery({ q: "le port", type: "", since: "", until: "" })).toBe("?q=le%20port");
    expect(searchQuery({ q: "port", type: "user", since: "2026-11-01", until: "2026-11-30" })).toBe("?q=port&type=user&since=2026-11-01&until=2026-11-30");
  });
});

describe("exportName", () => {
  it("names the file with the day and the project, keeping nothing a file name should not have", () => {
    expect(exportName("2026-12-06T09:00:00", "")).toBe("lutin-memory-2026-12-06.json");
    expect(exportName("2026-12-06T09:00:00", "p/../1")).toBe("lutin-memory-p1-2026-12-06.json");
    expect(exportName("", "")).toBe("lutin-memory.json");
  });
});

describe("importBody", () => {
  it("wraps the file without touching it, so that 1.0 stays 1.0 for the hash", () => {
    const body = importBody('{"memories": [{"confidence": 1.0}]}', true);
    expect(body).toContain('"confidence": 1.0');
    expect(JSON.parse(body)).toEqual({ bundle: { memories: [{ confidence: 1 }] }, dry_run: true });
    expect(JSON.parse(importBody("{}", false)).dry_run).toBe(false);
  });
});
