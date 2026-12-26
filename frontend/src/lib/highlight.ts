// Colours for the code of an answer. What is here is small and loaded with the page: the names of the languages, and the cutting of a block of code into
// lines that are coloured once and never again. The grammars and what reads them (Shiki, ADR 0058) run in a worker (highlight_worker.ts), started with the
// first block whose language is known: reading a grammar takes up to a third of a second the first time, and no text written by a model can hold the page.
// No HTML is ever produced: components/Code.svelte draws each run of text as a text node in a <span class>.

export type Kind = "plain" | "comment" | "string" | "number" | "keyword" | "function" | "type" | "inserted" | "deleted";
export type Run = { kind: Kind; text: string };
export type Line = readonly Run[];
// The names the models write after ``` for each grammar of highlight_engine.ts (its own name first).
const LANGUAGES = `javascript js mjs cjs node|typescript ts mts cts|jsx|tsx|python py python3|shellscript sh bash zsh shell console|powershell ps1 pwsh|json|jsonc json5
  yaml yml|toml|html htm|css|scss|less|sql mysql postgresql postgres sqlite|rust rs|go golang|java|c h|cpp c++ cc hpp cxx|csharp cs c#|php|ruby rb|kotlin kt kts|swift
  markdown md|diff patch|docker dockerfile|svelte|vue|xml svg|ini properties conf|lua|r|scala|dart`;
const GRAMMARS = new Map(LANGUAGES.split(/[|\n]/).flatMap((group) => {
  const names = group.trim().split(/\s+/);
  return names.map((name): [string, string] => [name, names[0]]);
}));

export const MAX_LENGTH = 100_000; // beyond that, plain

/** The grammar that reads a language as a model names it, or null: its code stays plain. */
export function grammarOf(language: string): string | null {
  return GRAMMARS.get(language.toLowerCase()) ?? null;
}

/** Colours the lines of one block, in order: each call goes on from what the one before left open (a comment, a string of several lines).
 * Null when it cannot be done: the code stays plain. */
export type Reader = { read: (code: string) => Promise<readonly Line[] | null>; close: () => void };

export type Asked = { block: number; grammar: string; code: string | null }; // to the worker; null: the block is finished
export type Answered = { block: number; lines: Line[] | null };

const PATIENCE = 20_000; // milliseconds without a word from the worker, the time to fetch a grammar included: then it is stopped, and the next block starts another

let worker: Worker | null = null;
let blocks = 0;
const asked = new Map<number, (lines: Line[] | null) => void>();
let watch: ReturnType<typeof setTimeout> | undefined;

function giveUp(): void {
  clearTimeout(watch);
  worker?.terminate();
  worker = null;
  const left = [...asked.values()];
  asked.clear();
  for (const answer of left) answer(null);
}

function wait(): void {
  clearTimeout(watch);
  if (asked.size) watch = setTimeout(giveUp, PATIENCE);
}

function start(): Worker {
  const started = new Worker(new URL("./highlight_worker.ts", import.meta.url), { type: "module" });
  started.onmessage = ({ data }: MessageEvent<Answered>) => {
    const answer = asked.get(data.block);
    asked.delete(data.block);
    wait();
    answer?.(data.lines);
  };
  started.onerror = giveUp;
  return started;
}

/** What colours one block of code in the worker. */
export function readerOf(grammar: string): Reader {
  const block = (blocks += 1);
  let mine: Worker | null = null; // what a block left open is known by the worker that read it, and by no other
  return {
    read(code) {
      return new Promise((resolve) => {
        try {
          worker ??= start();
        } catch {
          return resolve(null);
        }
        mine ??= worker;
        if (mine !== worker) return resolve(null);
        asked.set(block, resolve);
        if (asked.size === 1) wait();
        mine.postMessage({ block, grammar, code } satisfies Asked);
      });
    },
    close() {
      asked.delete(block);
      wait();
      if (mine && mine === worker) mine.postMessage({ block, grammar, code: null } satisfies Asked);
    },
  };
}

const LINES_AT_ONCE = 60; // what the page draws in one go

// The last blocks read to their end. The stored answer takes the place of the one that was being written, block for block: it has its colours at once.
const REMEMBERED = 60;
const remembered = new Map<string, readonly Line[]>();

function remember(key: string, lines: readonly Line[]): void {
  remembered.delete(key);
  remembered.set(key, lines);
  if (remembered.size > REMEMBERED) remembered.delete(remembered.keys().next().value as string);
}

// The blocks that are being read, the last ones first out. A stored answer that comes before its code was read to the end begins with the colours the
// screen already shows, while it is read again from its first line: they never go away and come back.
const UNDERWAY = 12;
type Progress = { grammar: string; read: string; lines: readonly Line[] };
const underway = new Map<object, Progress>();

function begun(grammar: string, text: string): Progress | undefined {
  let best: Progress | undefined;
  for (const one of underway.values()) if (one.grammar === grammar && text.startsWith(one.read) && one.read.length > (best?.read.length ?? 0)) best = one;
  return best;
}

/** The coloured lines of a block of code, and what follows them, still plain. */
export type Coloured = { lines: readonly Line[]; rest: string };

/** Colours one block of code as it is written: a line is read once, when it is whole, so an answer of any length costs the same per line and what is
 * coloured never changes colour. Its line breaks are those of lib/markdown.ts: "\n" alone. */
export class Colouring {
  #read = ""; // the lines already coloured, each with its line break
  #lines: readonly Line[] = [];
  #before: Progress | undefined; // what another block had read of the same code: drawn until this one has read as much
  #code = "";
  #whole = false;
  #reader: Reader | null = null;
  #busy = false;
  #over = false;

  /** `changed` is called each time lines have taken their colours. */
  constructor(private readonly grammar: string, private readonly changed: () => void, private readonly open: () => Reader = () => readerOf(grammar)) {}

  /** The code as it is now. `whole`: nothing will be added to it, so its last line is coloured too. */
  write(code: string, whole: boolean): void {
    this.#code = code;
    this.#whole = whole;
    if (!this.#follows(this.#read)) this.#restart();
    const known = whole && !this.#read ? remembered.get(this.grammar + "\n" + code) : undefined;
    if (known) {
      this.#read = code + "\n";
      this.#lines = known;
      this.changed();
    } else if (!this.#read && !this.#before) {
      this.#before = begun(this.grammar, code + "\n");
      if (this.#before) this.changed();
    }
    void this.#advance();
  }

  /** What to draw for `code`: put end to end, with a line break between two lines, it is the code to the character, whatever has been coloured. */
  shown(code: string): Coloured {
    const text = code + "\n";
    const before = this.#before && this.#before.read.length > this.#read.length && text.startsWith(this.#before.read) ? this.#before : null;
    const { read, lines } = before ?? { read: this.#read, lines: this.#lines };
    if (!read || !text.startsWith(read)) return { lines: [], rest: code };
    return { lines, rest: code.slice(read.length - 1) };
  }

  close(): void {
    this.#over = true;
    this.#reader?.close();
    this.#reader = null;
  }

  #follows(read: string): boolean {
    return (this.#code + "\n").startsWith(read);
  }

  #restart(): void {
    this.#reader?.close();
    this.#reader = null;
    this.#busy = false;
    this.#read = "";
    this.#lines = [];
    this.#before = undefined;
    underway.delete(this);
  }

  async #advance(): Promise<void> {
    while (!this.#busy && !this.#over) {
      const text = this.#code + "\n";
      const end = this.#whole ? text.length : this.#code.lastIndexOf("\n") + 1;
      const from = this.#read.length;
      if (from >= end) return;
      let to = from;
      for (let n = 0; n < LINES_AT_ONCE && to < end; n += 1) to = text.indexOf("\n", to) + 1;
      const reader = (this.#reader ??= this.open());
      this.#busy = true;
      const lines = await reader.read(text.slice(from, to - 1));
      if (reader !== this.#reader) return; // closed, or started again on another code
      this.#busy = false;
      if (!lines) return this.close(); // what is coloured stays so, the rest stays plain
      if (this.#follows(text.slice(0, to))) {
        this.#read = text.slice(0, to);
        this.#lines = [...this.#lines, ...lines];
        underway.delete(this);
        if (to === text.length) remember(this.grammar + "\n" + this.#code, this.#lines);
        else underway.set(this, { grammar: this.grammar, read: this.#read, lines: this.#lines });
        if (underway.size > UNDERWAY) underway.delete(underway.keys().next().value as object);
        this.changed();
      } else this.#restart();
    }
  }
}
