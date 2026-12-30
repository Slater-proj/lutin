// What a model writes for the machine, made readable for a person: the raw text of a tool call that was never run is not shown, the arguments of a
// tool are lines instead of JSON, and a form is read as its questions.

const RAW_CALL = /(?:\[TOOL_CALLS\]|<\|tool_call\|>|<\|python_tag\|>|<tool_call>)[\s*:`]{0,8}(?:[A-Za-z_]\w{0,80})?[\s*:`]{0,8}(?:\[(?:CALL_ID|ARGS)\]|[[{])|<function=[A-Za-z_]+>/g;

/** The text of an answer up to the first raw tool call in it (`raw_call_at` in agent/tool_calls.py). An example in a block of code or between
 * backquotes stays: it is a text about calls. */
export function withoutRawCalls(text: string): string {
  for (const found of text.matchAll(RAW_CALL)) {
    const before = text.slice(0, found.index);
    const line = before.slice(before.lastIndexOf("\n") + 1);
    if ((before.split("```").length - 1) % 2 === 0 && (line.split("`").length - 1) % 2 === 0) return before.trimEnd();
  }
  return text;
}

export interface ArgumentLine {
  name: string;
  value: string;
  language: string; // of a long one: the ending of the file it goes into, "" when no file is named
  long: boolean; // a text of several lines, or a very long one: shown in its own box
}

/** The arguments of a tool call, one line each; [] when there is none. */
export function argumentLines(value: unknown): ArgumentLine[] {
  if (value === null || value === undefined || value === "") return [];
  const entries: [string, unknown][] = typeof value === "object" && !Array.isArray(value) ? Object.entries(value as Record<string, unknown>) : [["", value]];
  const ending = /\.([A-Za-z0-9]+)$/.exec(entries.map(([, one]) => one).find((one): one is string => typeof one === "string" && !one.includes("\n") && /[^\s.]\.[A-Za-z0-9]{1,8}$/.test(one)) ?? "")?.[1] ?? "";
  return entries
    .map(([name, one]) => {
      const simple = Array.isArray(one) && one.every((item) => typeof item !== "object");
      const text = typeof one === "string" ? one : simple ? (one as unknown[]).join(", ") : typeof one === "object" && one !== null ? JSON.stringify(one, null, 2) : String(one ?? "");
      const long = text.includes("\n") || text.length > 160;
      return { name: name.replaceAll("_", " "), value: text, language: long ? ending.toLowerCase() : "", long };
    })
    .filter((line) => line.value !== "");
}

export interface AskedForm {
  title: string;
  intro: string;
  questions: { text: string; options: string[] }[];
}

/** The form a model put to the person (`demander`), or null for another tool or for arguments that are not one. */
export function askedForm(name: string, value: unknown): AskedForm | null {
  if (name !== "demander" || typeof value !== "object" || value === null) return null;
  const form = value as Record<string, unknown>;
  if (!Array.isArray(form.questions)) return null;
  const text = (one: unknown): string => (typeof one === "string" ? one : "");
  const questions = (form.questions as unknown[]).flatMap((one) => {
    const question = (typeof one === "string" ? { question: one } : (one ?? {})) as Record<string, unknown>;
    const said = text(question.question) || text(question.texte) || text(question.label);
    return said ? [{ text: said, options: Array.isArray(question.options) ? question.options.map((option) => (typeof option === "string" ? option : text((option as Record<string, unknown> | null)?.label))).filter(Boolean) : [] }] : [];
  });
  return questions.length ? { title: text(form.titre) || text(form.title), intro: text(form.intro), questions } : null;
}
