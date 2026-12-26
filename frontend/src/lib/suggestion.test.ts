import { beforeEach, describe, expect, it } from "vitest";
import type { CatalogEntry } from "./catalog";
import { SUGGEST_TOOL, catalogue, connectorOf, forgetCatalogue, setupLink, suggestionOf } from "./suggestion";

describe("a suggestion in a tool call", () => {
  it("is read from the call of the tool, with its reason as one short plain line", () => {
    expect(suggestionOf(SUGGEST_TOOL, { connecteur: "github", raison: "  to read\n the   issues " })).toEqual({ connector: "github", reason: "to read the issues" });
    expect(suggestionOf(SUGGEST_TOOL, { connecteur: "github" })).toEqual({ connector: "github", reason: "" });
    expect(suggestionOf(SUGGEST_TOOL, { connecteur: "github", raison: "x".repeat(900) })!.reason).toHaveLength(200);
  });
  it("is nothing for another tool or for an id that is not one", () => {
    expect(suggestionOf("lire", { connecteur: "github" })).toBeNull();
    for (const bad of [undefined, null, "github", 12, {}, { connecteur: 3 }, { connecteur: "" }, { connecteur: "../x" }, { connecteur: "a b" }, { connecteur: "GitHub" }, { connecteur: "x".repeat(60) }]) {
      expect(suggestionOf(SUGGEST_TOOL, bad), JSON.stringify(bad)).toBeNull();
    }
  });
  it("keeps what the model wrote as text: a link or a tag in the reason is just characters", () => {
    expect(suggestionOf(SUGGEST_TOOL, { connecteur: "github", raison: "<b>go</b> [x](javascript:alert(1))" })!.reason).toBe("<b>go</b> [x](javascript:alert(1))");
  });
});

describe("the address of a connector in the store", () => {
  it("is built and read back", () => {
    expect(setupLink("github")).toBe("#/extensions/store/connectors/github");
    expect(connectorOf("#/extensions/store/connectors/github")).toBe("github");
    expect(connectorOf("#/extensions/store/connectors")).toBe("");
    expect(connectorOf("#/extensions/store/github")).toBe("");
    expect(connectorOf("#/extensions/store/connectors/..%2Fx")).toBe("");
    expect(connectorOf("")).toBe("");
  });
});

describe("the catalogue read for the cards", () => {
  beforeEach(() => forgetCatalogue());
  const entry = { id: "github" } as CatalogEntry;
  it("is read once for several cards", async () => {
    let reads = 0;
    const read = async (): Promise<CatalogEntry[]> => (reads++, [entry]);
    await Promise.all([catalogue(1000, read), catalogue(1500, read), catalogue(2000, read)]);
    expect(reads).toBe(1);
    await catalogue(1000 + 31_000, read);
    expect(reads).toBe(2);
  });
  it("is read again after a failure", async () => {
    let reads = 0;
    const read = async (): Promise<CatalogEntry[]> => {
      reads++;
      if (reads === 1) throw new Error("down");
      return [entry];
    };
    await expect(catalogue(1000, read)).rejects.toThrow("down");
    await expect(catalogue(1001, read)).resolves.toEqual([entry]);
  });
});
