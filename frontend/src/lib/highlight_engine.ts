// The colouring of code by Shiki (ADR 0058), run by highlight_worker.ts: the grammars of VS Code, one file per language, read with the regular
// expressions of the browser (its WebAssembly engine would need the page's policy loosened). No colour is written here and none goes through a style
// attribute, which the policy refuses: the "theme" below gives each scope a kind of text, and components/Code.svelte gives each kind a colour of tokens.css.
import { createJavaScriptRegexEngine } from "@shikijs/engine-javascript";
import { codeToTokensBase, createShikiPrimitiveAsync, getLastGrammarState, type GrammarState, type LanguageInput, type ShikiPrimitive, type ThemeRegistration } from "@shikijs/primitive";
import type { Kind, Line, Run } from "./highlight";

/** Colours whole lines. `state` is what the lines before left open: undefined at the start of the code. */
export type Tokenizer = (code: string, state: unknown) => { lines: Line[]; state: unknown };

export const GRAMMARS: Record<string, LanguageInput> = {
  c: () => import("@shikijs/langs/c"),
  cpp: () => import("@shikijs/langs/cpp"),
  csharp: () => import("@shikijs/langs/csharp"),
  css: () => import("@shikijs/langs/css"),
  dart: () => import("@shikijs/langs/dart"),
  diff: () => import("@shikijs/langs/diff"),
  docker: () => import("@shikijs/langs/docker"),
  go: () => import("@shikijs/langs/go"),
  html: () => import("@shikijs/langs/html"),
  ini: () => import("@shikijs/langs/ini"),
  java: () => import("@shikijs/langs/java"),
  javascript: () => import("@shikijs/langs/javascript"),
  json: () => import("@shikijs/langs/json"),
  jsonc: () => import("@shikijs/langs/jsonc"),
  jsx: () => import("@shikijs/langs/jsx"),
  kotlin: () => import("@shikijs/langs/kotlin"),
  less: () => import("@shikijs/langs/less"),
  lua: () => import("@shikijs/langs/lua"),
  markdown: () => import("@shikijs/langs/markdown"),
  php: () => import("@shikijs/langs/php"),
  powershell: () => import("@shikijs/langs/powershell"),
  python: () => import("@shikijs/langs/python"),
  r: () => import("@shikijs/langs/r"),
  ruby: () => import("@shikijs/langs/ruby"),
  rust: () => import("@shikijs/langs/rust"),
  scala: () => import("@shikijs/langs/scala"),
  scss: () => import("@shikijs/langs/scss"),
  shellscript: () => import("@shikijs/langs/shellscript"),
  sql: () => import("@shikijs/langs/sql"),
  svelte: () => import("@shikijs/langs/svelte"),
  swift: () => import("@shikijs/langs/swift"),
  toml: () => import("@shikijs/langs/toml"),
  tsx: () => import("@shikijs/langs/tsx"),
  typescript: () => import("@shikijs/langs/typescript"),
  vue: () => import("@shikijs/langs/vue"),
  xml: () => import("@shikijs/langs/xml"),
  yaml: () => import("@shikijs/langs/yaml"),
};

// The kind of text of each scope of the grammars; the most precise scope wins, whatever the order.
const SCOPES: Record<Kind, string[]> = {
  plain: [
    "keyword.operator", "punctuation.separator", "punctuation.terminator", "storage.type.function.arrow", "meta.template.expression", "meta.embedded", "meta.interpolation",
    "string.unquoted.argument.shell", "string.unquoted.plain.out.yaml", "string.unquoted.block.yaml", "punctuation.definition.tag", "constant.other.database-name", "constant.other.table-name",
  ],
  comment: ["comment", "punctuation.definition.comment", "meta.diff.header", "meta.diff.index", "punctuation.definition.quote"],
  string: ["string", "punctuation.definition.string", "markup.inline.raw", "string.regexp keyword.operator", "constant.other.symbol", "constant.character.escape"],
  number: ["constant", "variable.language", "support.constant", "keyword.other.unit", "constant.character.format"],
  keyword: [
    "keyword", "storage", "entity.name.tag", "keyword.operator.expression", "keyword.operator.new", "keyword.operator.logical.python", "keyword.operator.word", "keyword.operator.sizeof",
    "punctuation.definition.template-expression", "markup.heading", "entity.name.section", "meta.diff.range", "punctuation.definition.keyword",
  ],
  function: [
    "entity.name.function", "support.function", "entity.name.command", "meta.function-call.generic", "entity.other.attribute-name", "support.type.property-name",
    "punctuation.support.type.property-name", "entity.name.tag.yaml", "keyword.other.definition.ini", "keyword.other.definition.properties", "markup.underline.link", "meta.object-literal.key",
  ],
  type: [
    "entity.name.type", "entity.name.class", "entity.name.namespace", "entity.other.inherited-class", "support.type", "support.class", "storage.type.java", "storage.type.generic.java",
    "storage.type.object.array.java", "variable.other.normal.shell", "variable.other.bracket.shell", "punctuation.definition.variable.shell",
  ],
  inserted: ["markup.inserted", "punctuation.definition.inserted", "meta.diff.header.to-file", "punctuation.definition.to-file"],
  deleted: ["markup.deleted", "punctuation.definition.deleted", "meta.diff.header.from-file", "punctuation.definition.from-file"],
};

// A theme only knows colours: each kind has one that is its rank (#000001, #000002…), read back below and never shown.
const KINDS = Object.keys(SCOPES) as Kind[];
const colour = (kind: Kind): string => "#" + (KINDS.indexOf(kind) + 1).toString(16).padStart(6, "0");
const THEME: ThemeRegistration = {
  name: "kinds",
  type: "light",
  fg: colour("plain"),
  bg: "#ffffff",
  settings: [{ settings: { foreground: colour("plain"), background: "#ffffff" } }, ...KINDS.map((kind) => ({ scope: SCOPES[kind], settings: { foreground: colour(kind) } }))],
};

const MAX_LINE = 2000; // a longer line (a minified file) stays plain
const LINE_TIME = 5000; // milliseconds, far more than the first line of the heaviest grammar takes: the end of a line that takes more is not read

let engine: Promise<ShikiPrimitive> | null = null;

function lineOf(tokens: { content: string; color?: string }[]): Line {
  const runs: Run[] = [];
  for (const { content, color } of tokens) {
    const kind = KINDS[Number.parseInt((color ?? "").slice(1), 16) - 1] ?? "plain";
    const last = runs[runs.length - 1];
    if (last && (last.kind === kind || !content.trim())) last.text += content; // blanks have no colour: they join what is before them
    else runs.push({ kind, text: content });
  }
  return runs;
}

/** What colours one of GRAMMARS; its file, and those of the languages it holds, are fetched here. */
export async function tokenizer(grammar: string): Promise<Tokenizer> {
  // `forgiving`: a rare expression the browser cannot run is skipped, the rest of its language is coloured
  engine ??= createShikiPrimitiveAsync({ themes: [THEME], langs: [], engine: createJavaScriptRegexEngine({ forgiving: true }) });
  const shiki = await engine;
  await shiki.loadLanguage(GRAMMARS[grammar]);
  return (code, state) => {
    const tokens = codeToTokensBase(shiki, code, { lang: grammar, theme: THEME.name, grammarState: state as GrammarState | undefined, tokenizeMaxLineLength: MAX_LINE, tokenizeTimeLimit: LINE_TIME });
    return { lines: tokens.map(lineOf), state: getLastGrammarState(shiki, tokens) };
  };
}
