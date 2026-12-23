import { describe, expect, it } from "vitest";
import { amount, dollars, keepChoice, keptChoice, monthName, offered, onlineValue, parseOnline, ranked, searched, shortTokens, type OnlineModel, type OnlineProvider, type OnlineView } from "./online";
import { parseChoice } from "./machines";

const provider = (id: string, more: Partial<OnlineProvider> = {}): OnlineProvider => ({ id, name: id.toUpperCase(), site: "", key_page: "", key: true, ready: true, detail: "", chosen: ["m-1"], ...more });
const model = (id: string, name = id): OnlineModel => ({ id, name, context: 0, output: 0, capabilities: null, price: null, chosen: false });

function memory(): Storage {
  const kept = new Map<string, string>();
  return { getItem: (key: string) => kept.get(key) ?? null, setItem: (key: string, value: string) => void kept.set(key, value), removeItem: (key: string) => void kept.delete(key) } as unknown as Storage;
}

describe("the online models in the menu", () => {
  it("are told apart from those of a machine, whatever their name holds", () => {
    const value = onlineValue("openrouter", "maker/model:free|x");
    expect(parseOnline(value, [provider("openrouter")])).toEqual({ engine: "openrouter", name: "OPENROUTER", model: "maker/model:free|x" });
    expect(parseOnline("|qwen3:8b", [provider("openrouter")])).toBeNull();
    expect(parseOnline("a1b2|qwen3:8b", [provider("a1b2")])).toBeNull();
    expect(parseOnline(onlineValue("gone", "m"), [provider("openrouter")])).toBeNull();
    expect(parseChoice("|qwen3:8b")).toEqual({ machine: "", model: "qwen3:8b" });
  });

  it("come from the providers that answer and have models chosen", () => {
    const view = { providers: [provider("a"), provider("b", { ready: false }), provider("c", { chosen: [] })] } as unknown as OnlineView;
    expect(offered(view).map((entry) => entry.id)).toEqual(["a"]);
    expect(offered(null)).toEqual([]);
  });

  it("are kept for their conversation, while the provider still offers them", () => {
    const storage = memory();
    keepChoice(storage, "c1", { engine: "a", name: "old name", model: "m-1" });
    expect(keptChoice(storage, "c1", [provider("a")])).toEqual({ engine: "a", name: "A", model: "m-1" });
    expect(keptChoice(storage, "c2", [provider("a")])).toBeNull();
    expect(keptChoice(storage, "c1", [provider("a", { chosen: [] })])).toBeNull();
    keepChoice(storage, "c1", null);
    expect(keptChoice(storage, "c1", [provider("a")])).toBeNull();
    expect(keptChoice(null, "c1", [provider("a")])).toBeNull();
  });
});

describe("money", () => {
  it("never shows a small cost as nothing", () => {
    expect(dollars(0, "en")).toBe("$0.00");
    expect(dollars(0.0004, "en")).toBe("< $0.01");
    expect(dollars(3.456, "en")).toBe("$3.46");
    expect(dollars(3.456, "fr").replace(/\s/g, " ")).toBe("3,46 $");
    expect(dollars(2000, "en")).toBe("$2,000");
  });

  it("reads an amount as it is typed in either language", () => {
    expect(amount("12,50")).toBe(12.5);
    expect(amount(" 10 ")).toBe(10);
    expect(amount("0")).toBeNull();
    expect(amount("0", true)).toBe(0);
    for (const wrong of ["", "-3", "1e3", "abc", "100001", null]) expect(amount(wrong), String(wrong)).toBeNull();
  });

  it("puts the dearest line first and fills what is missing", () => {
    expect(ranked({ a: { cost: 1, sends: 2 }, b: { cost: 3 } })).toEqual([
      { id: "b", cost: 3, tokens_in: 0, tokens_out: 0, sends: 0 },
      { id: "a", cost: 1, tokens_in: 0, tokens_out: 0, sends: 2 },
    ]);
  });

  it("names a month", () => {
    expect(monthName("2026-12", "en")).toBe("December 2026");
    expect(monthName("2026-12", "fr")).toBe("décembre 2026");
  });
});

describe("the list of a provider", () => {
  it("is searched by words in any order, accents aside, the chosen ones first", () => {
    const all = [model("x/small", "Petit Modèle"), model("x/large", "Grand Modèle"), model("y/code")];
    expect(searched(all, "modele petit", new Set()).map((entry) => entry.id)).toEqual(["x/small"]);
    expect(searched(all, "", new Set(["y/code"])).map((entry) => entry.id)).toEqual(["y/code", "x/small", "x/large"]);
  });

  it("says a length in short", () => {
    expect([1_000_000, 1_048_576, 200_000, 8192, 512].map(shortTokens)).toEqual(["1M", "1M", "200k", "8k", "512"]);
  });
});
