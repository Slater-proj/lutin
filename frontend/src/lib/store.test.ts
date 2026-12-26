import { describe, expect, it } from "vitest";
import type { CatalogEntry } from "./catalog";
import { POPULAR, SKILL_PICKS, SKILL_THEMES, connectorCategories, directoryPath, filterConnectors, formatInstalls, mergeDirectory, mergeHits, needsOf, picksFor, safeLink, searchTerms, sortConnectors, type DirectoryHit, type Hit } from "./store";

function entry(id: string, over: Partial<CatalogEntry> = {}): CatalogEntry {
  return { id, name: id, description: "", category: "web", popular: false, online: false, source: "", runner: "npx", version: "1.0.0", installed: false, prerequisite: "", fields: [], ...over };
}

function hit(repo: string, dir: string): Hit {
  return { repo, dir, name: dir, description: "", files: 1, bytes: 10, scripts: false, license: "", tokens: 5 };
}

describe("the themes and the picks", () => {
  it("name a theme that exists for every pick, and no pick twice", () => {
    const themes = new Set(SKILL_THEMES.map((theme) => theme.id));
    for (const pick of SKILL_PICKS) {
      expect(pick.themes.length).toBeGreaterThan(0);
      for (const id of pick.themes) expect(themes.has(id), pick.id + " -> " + id).toBe(true);
      expect(pick.dir.endsWith(pick.id), pick.id).toBe(true);
    }
    expect(new Set(SKILL_PICKS.map((pick) => pick.repo + "/" + pick.dir)).size).toBe(SKILL_PICKS.length);
  });
  it("give each theme a few words to search, and each id once", () => {
    expect(new Set(SKILL_THEMES.map((theme) => theme.id)).size).toBe(SKILL_THEMES.length);
    for (const theme of SKILL_THEMES) expect(theme.terms.length, theme.id).toBeGreaterThan(0);
  });
  it("show every pick without a theme and only the ones of the theme otherwise", () => {
    expect(picksFor(null)).toHaveLength(SKILL_PICKS.length);
    const design = picksFor("design");
    expect(design.length).toBeGreaterThan(0);
    expect(design.every((pick) => pick.themes.includes("design"))).toBe(true);
    expect(picksFor("nothing")).toEqual([]);
  });
});

describe("searchTerms", () => {
  it("searches what was typed as one search, and the words of the theme when nothing was typed", () => {
    expect(searchTerms("  pdf forms ", SKILL_THEMES[0])).toEqual(["pdf forms"]);
    expect(searchTerms("", SKILL_THEMES[0])).toEqual([...SKILL_THEMES[0].terms]);
    expect(searchTerms("   ", null)).toEqual([]);
  });
});

describe("mergeHits", () => {
  it("keeps a skill found by two searches once, where it was first found", () => {
    const merged = mergeHits([[hit("a/b", "x"), hit("a/b", "y")], [hit("a/b", "y"), hit("c/d", "y")]]);
    expect(merged.map((item) => item.repo + "/" + item.dir)).toEqual(["a/b/x", "a/b/y", "c/d/y"]);
  });
});

describe("formatInstalls", () => {
  it("shortens big figures", () => {
    expect(formatInstalls(950)).toBe("950");
    expect(formatInstalls(1_000)).toBe("1k");
    expect(formatInstalls(4_700)).toBe("4.7k");
    expect(formatInstalls(245_736)).toBe("246k");
    expect(formatInstalls(1_200_000)).toBe("1.2M");
    expect(formatInstalls(3_000_000)).toBe("3M");
    expect(formatInstalls(4_700, "fr")).toBe("4,7k");
  });
});

describe("the connectors", () => {
  it("say what each one asks for, once per kind, and only what is required", () => {
    const field = (type: "folder" | "secret", required: boolean) => ({ key: type + required, type, required, multiple: false, label: "", example: "" });
    expect(needsOf(entry("a", { fields: [field("folder", true), field("folder", true), field("secret", false)] }))).toEqual(["folder"]);
    expect(needsOf(entry("b", { fields: [field("secret", true), field("folder", true)] }))).toEqual(["secret", "folder"]);
    expect(needsOf(entry("c"))).toEqual([]);
  });
  it("put the popular ones first, then those not plugged in, then by name", () => {
    const sorted = sortConnectors([entry("zeta"), entry("alpha", { installed: true }), entry("beta", { popular: true, installed: true }), entry("gamma", { popular: true })]);
    expect(sorted.map((item) => item.id)).toEqual(["gamma", "beta", "zeta", "alpha"]);
  });
  it("filter by category and by every word of the query, in the name, the description or the category", () => {
    const entries = [entry("git", { category: "code", description: "history of a repository" }), entry("sql", { category: "data", description: "query a database" }), entry("fetch", { category: "web", description: "read a page" })];
    expect(filterConnectors(entries, "", null)).toHaveLength(3);
    expect(filterConnectors(entries, "", "data").map((item) => item.id)).toEqual(["sql"]);
    expect(filterConnectors(entries, "QUERY database", null).map((item) => item.id)).toEqual(["sql"]);
    expect(filterConnectors(entries, "database page", null)).toEqual([]);
    expect(filterConnectors(entries, "code", null).map((item) => item.id)).toEqual(["git"]);
    expect(filterConnectors([entry("a", { popular: true }), entry("b")], "", POPULAR).map((item) => item.id)).toEqual(["a"]);
  });
  it("list the categories in the order the popular ones give", () => {
    const entries = [entry("a", { category: "tools" }), entry("b", { category: "code", popular: true }), entry("c", { category: "web" }), entry("d", { category: "code" })];
    expect(connectorCategories(entries)).toEqual(["code", "tools", "web"]);
  });
});

describe("safeLink", () => {
  it("only lets an https address through", () => {
    expect(safeLink("https://github.com/modelcontextprotocol/servers")).toBe("https://github.com/modelcontextprotocol/servers");
    for (const bad of ["javascript:alert(1)", "http://example.org", "file:///etc/passwd", "https://a b", "", 'https://x"onmouseover="y']) expect(safeLink(bad), bad).toBe("");
  });
});

function found(repo: string, skill: string, installs: number): DirectoryHit {
  return { repo, skill, name: skill, installs, url: "https://skills.sh/" + repo + "/" + skill, listed: false };
}

describe("the directory", () => {
  it("puts the answers of several searches together, once each, the most installed first", () => {
    const merged = mergeDirectory([
      [found("a/b", "pdf", 50), found("c/d", "sql", 900)],
      [found("A/B", "PDF", 50), found("e/f", "tests", 50), found("g/h", "docs", 10)],
    ]);
    expect(merged.map((hit) => hit.skill)).toEqual(["sql", "pdf", "tests", "docs"]);
  });
  it("keeps the order of the directory among skills installed as often", () => {
    const merged = mergeDirectory([[found("a/b", "z", 5), found("a/b", "a", 5), found("a/b", "m", 5)]]);
    expect(merged.map((hit) => hit.skill)).toEqual(["z", "a", "m"]);
  });
  it("asks nothing for fewer than two letters and sends the words clean otherwise", () => {
    expect(directoryPath("")).toBeNull();
    expect(directoryPath(" a ")).toBeNull();
    expect(directoryPath("  pdf   forms ")).toBe("/third-party-skills/directory?q=pdf%20forms");
    expect(directoryPath("a&b=c")).toBe("/third-party-skills/directory?q=a%26b%3Dc");
    expect(directoryPath("x".repeat(300))!.length).toBeLessThan(160);
  });
});
