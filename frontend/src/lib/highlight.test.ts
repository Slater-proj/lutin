import { describe, expect, it } from "vitest";
import tokens from "../styles/tokens.css?raw";
import { Colouring, grammarOf, type Line, type Reader, type Run } from "./highlight";
import { GRAMMARS, tokenizer } from "./highlight_engine";

/** What highlight_worker.ts does, without a worker (there is none here; the browser tests run the real one). */
function reader(grammar: string, seen: string[] = []): Reader {
  let state: unknown;
  return {
    async read(code) {
      seen.push(code);
      const read = (await tokenizer(grammar))(code, state);
      state = read.state;
      return read.lines;
    },
    close() {},
  };
}

/** A block of code as Code.svelte colours it; `settle` waits for its lines to have taken their colours. */
function block(grammar: string, seen?: string[]): { colouring: Colouring; settle: () => Promise<void> } {
  const colouring = new Colouring(grammar, () => undefined, () => reader(grammar, seen));
  return { colouring, settle: () => new Promise((resolve) => setTimeout(resolve, 0)) };
}

async function colour(code: string, language: string): Promise<{ lines: readonly Line[]; rest: string }> {
  const grammar = grammarOf(language);
  if (!grammar) return { lines: [], rest: code };
  const { colouring, settle } = block(grammar);
  await tokenizer(grammar);
  colouring.write(code, true);
  await settle();
  return colouring.shown(code);
}

const written = ({ lines, rest }: { lines: readonly Line[]; rest: string }): string => lines.map((line) => line.map((run) => run.text).join("")).join("\n") + rest;
const kinds = async (code: string, language: string) => (await colour(code, language)).lines.flat().filter((r: Run) => r.kind !== "plain").map((r: Run) => [r.kind, r.text.trim()]);

describe("highlight", () => {
  it("colours the keywords, names, strings, numbers and comments of Python", async () => {
    expect(await kinds('def f(x):  # note\n    return "a" + 42', "python")).toEqual([
      ["keyword", "def"], ["function", "f"], ["comment", "# note"], ["keyword", "return"], ["string", '"a"'], ["number", "42"],
    ]);
  });

  it("never loses a character: the runs put back give the code, in every language", async () => {
    const code = "const a = `x\n\ty`; // end\n\n<b class='z'>#{1} \"é\" 😀</b>\n/* \\ ''' $x 1.5e3\n\n";
    for (const language of [...Object.keys(GRAMMARS), "ts", "brainfuck"]) expect(written(await colour(code, language)), language).toBe(code);
    for (const short of ["", "\n", "x", "x\n"]) expect(written(await colour(short, "ts"))).toBe(short);
  }, 60_000); // 37 grammars read one after the other

  it("does not take a comment marker inside a string for a comment", async () => {
    expect(await kinds('const url = "http://x.org"', "js")).toEqual([["keyword", "const"], ["string", '"http://x.org"']]);
  });

  it("lets an unfinished string or comment run to the end", async () => {
    expect(await kinds('x = "abc', "python")).toEqual([["string", '"abc']]);
    expect(await kinds("a /* open\nstill", "c")).toEqual([["comment", "/* open"], ["comment", "still"]]);
  });

  it("leaves an unknown language plain, and a line too long to be read", async () => {
    expect(await colour("def f(): pass", "brainfuck")).toEqual({ lines: [], rest: "def f(): pass" });
    expect((await colour("1".repeat(30000), "python")).lines).toEqual([[{ kind: "plain", text: "1".repeat(30000) }]]);
    expect(grammarOf("Python")).toBe("python");
    expect(grammarOf("")).toBeNull();
    expect(grammarOf("constructor")).toBeNull();
  });

  it("does not cut a number out of a word", async () => {
    expect(await kinds("var x1 = 2", "js")).toEqual([["keyword", "var"], ["number", "2"]]);
  });

  it("knows the names models give to languages, each with its grammar", () => {
    const names = "js javascript mjs ts typescript jsx tsx py python python3 json jsonc sh bash zsh shell console powershell ps1 yml yaml toml ini sql css scss less html xml svg c cpp c++ h cs csharp rust rs go golang java kotlin swift scala dart php ruby rb markdown md diff dockerfile svelte vue lua r";
    for (const name of names.split(" ")) expect(Object.keys(GRAMMARS), name).toContain(grammarOf(name));
  });

  it("tells the keys of JSON from its values, and the lines a diff adds and removes", async () => {
    expect(await kinds('{"a": "b", "n": [1, true]}', "json")).toEqual([["function", '"a"'], ["string", '"b"'], ["function", '"n"'], ["number", "1"], ["number", "true"]]);
    expect(await kinds("@@ -1 +1 @@\n-old\n+new\n same", "diff")).toEqual([["keyword", "@@ -1 +1 @@"], ["deleted", "-old"], ["inserted", "+new"]]);
  });

  it("colours what a template holds as code, not as text", async () => {
    expect(await kinds("`a ${b + 1} c`", "ts")).toEqual([["string", "`a"], ["keyword", "${"], ["number", "1"], ["keyword", "}"], ["string", "c`"]]);
  });
});

describe("a block of code being written", () => {
  const code = 'def f():\n    """One\n    two"""\n    return 1\n';

  it("colours each line once, when it is whole, as if the code had come at once", async () => {
    const seen: string[] = [];
    await tokenizer("python");
    const { colouring, settle } = block("python", seen);
    let before: readonly Line[] = [];
    for (let end = 0; end <= code.length; end += 1) {
      const text = code.slice(0, end);
      colouring.write(text, false);
      expect(written(colouring.shown(text))).toBe(text); // before the colours come
      await settle();
      const shown = colouring.shown(text);
      expect(written(shown)).toBe(text);
      expect(shown.lines).toHaveLength(text.split("\n").length - 1);
      expect(before.every((line, at) => line === shown.lines[at])).toBe(true); // the same lines: nothing is drawn again
      before = shown.lines;
    }
    expect(seen.join("\n")).toBe(code.slice(0, -1));
    colouring.write(code, true);
    await settle();
    expect(colouring.shown(code)).toEqual(await colour(code, "python"));
  });

  it("keeps its lines when a fence half written leaves the code, and starts again when the code is another", async () => {
    const seen: string[] = [];
    await tokenizer("python");
    const { colouring, settle } = block("python", seen);
    colouring.write("x = 1\n``", false);
    await settle();
    colouring.write("x = 1", true);
    await settle();
    expect(written(colouring.shown("x = 1"))).toBe("x = 1");
    expect(seen).toEqual(["x = 1"]);
    colouring.write("y = 2", true);
    expect(colouring.shown("y = 2")).toEqual({ lines: [], rest: "y = 2" });
    await settle();
    expect(colouring.shown("y = 2").lines).toHaveLength(1);
  });

  it("drops what comes back for a code that is no longer the one shown", async () => {
    const answers: ((lines: Line[]) => void)[] = [];
    const colouring = new Colouring("python", () => undefined, () => ({ read: () => new Promise((resolve) => answers.push(resolve)), close() {} }));
    colouring.write("one", true);
    colouring.write("two", true);
    answers[0]([[{ kind: "keyword", text: "one" }]]);
    await new Promise((resolve) => setTimeout(resolve, 0));
    expect(written(colouring.shown("two"))).toBe("two");
    answers.at(-1)!([[{ kind: "keyword", text: "two" }]]);
    await new Promise((resolve) => setTimeout(resolve, 0));
    expect(colouring.shown("two")).toEqual({ lines: [[{ kind: "keyword", text: "two" }]], rest: "" });
  });

  it("has its colours at once when the same block is drawn again, as when the stored answer replaces the one being written", async () => {
    const text = "again = 1\nand = 2";
    const first = await colour(text, "python");
    const { colouring } = block("python");
    colouring.write(text, true);
    expect(colouring.shown(text)).toEqual(first);
    const other = block("ruby").colouring;
    other.write(text, true);
    expect(other.shown(text)).toEqual({ lines: [], rest: text });
  });

  it("keeps the colours already drawn when the stored answer comes before its code was read to the end", async () => {
    const text = "early = 1\nlate = 2\nlast = 3";
    await tokenizer("python");
    const writing = block("python");
    writing.colouring.write(text.slice(0, 14), false);
    await writing.settle();
    const drawn = writing.colouring.shown(text);
    expect(drawn.lines).toHaveLength(1);
    const stored = block("python");
    stored.colouring.write(text, true); // the one being written is closed after this one is there
    writing.colouring.close();
    expect(stored.colouring.shown(text)).toEqual(drawn);
    await stored.settle();
    expect(stored.colouring.shown(text)).toEqual(await colour(text, "python"));
    const other = block("python").colouring;
    other.write("other = 1\nx", true);
    expect(other.shown("other = 1\nx").lines).toEqual([]);
  });

  it("stays as written when the colours cannot be had", async () => {
    let asked = 0;
    const colouring = new Colouring("python", () => undefined, () => ({ read: () => ((asked += 1), Promise.resolve(null)), close() {} }));
    for (const text of ["a\n", "a\nb\n"]) {
      colouring.write(text, false);
      await new Promise((resolve) => setTimeout(resolve, 0));
      expect(colouring.shown(text)).toEqual({ lines: [], rest: text });
    }
    expect(asked).toBe(1);
  });

  it("takes a long code in pieces the page can draw", async () => {
    const seen: string[] = [];
    const long = Array.from({ length: 500 }, (_, n) => "x" + n + " = " + n).join("\n");
    const { colouring } = block("python", seen);
    colouring.write(long, true);
    while (colouring.shown(long).lines.length < 500) await new Promise((resolve) => setTimeout(resolve, 0));
    expect(written(colouring.shown(long))).toBe(long);
    expect(Math.max(...seen.map((piece) => piece.split("\n").length))).toBeLessThanOrEqual(60);
  });
});

describe("the colours of code", () => {
  const value = (name: string): string[] => (new RegExp("--" + name + ": light-dark\\((#[0-9a-f]{6}), (#[0-9a-f]{6})\\)").exec(tokens) as RegExpExecArray).slice(1);
  const light = (hex: string): number => {
    const [r, g, b] = [1, 3, 5].map((at) => Number.parseInt(hex.slice(at, at + 2), 16) / 255).map((c) => (c <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4));
    return 0.2126 * r + 0.7152 * g + 0.0722 * b;
  };

  it("are read easily on the ground of a block, in both themes (WCAG AA)", () => {
    const names = [...new Set([...tokens.matchAll(/--(color-syntax-[a-z]+):/g)].map((m) => m[1]))];
    expect(names.length).toBeGreaterThanOrEqual(8);
    for (const name of names) {
      for (const theme of [0, 1]) {
        const [a, b] = [light(value(name)[theme]), light(value("color-code-bg")[theme])];
        expect((Math.max(a, b) + 0.05) / (Math.min(a, b) + 0.05), name + (theme ? " dark" : " light")).toBeGreaterThanOrEqual(4.5);
      }
    }
  });
});
