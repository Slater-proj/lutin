// The texts of the interface, in the language of the page (`<html lang>`, written by the server). Each language is a file of its own (messages.en.ts,
// messages.fr.ts): the page fetches its own before anything is drawn (main.ts), never both.
import type { en } from "./messages.en";

export type MessageKey = keyof typeof en;
type Language = "en" | "fr";
type Texts = Record<MessageKey, string>;

const texts: Partial<Record<Language, Texts>> = {};

export function setTexts(lang: Language, read: Texts): void {
  texts[lang] = read;
}

/** Fetches the texts of the page. A change of language reloads the page, so this happens once. */
export async function loadTexts(lang: Language = language()): Promise<void> {
  setTexts(lang, lang === "fr" ? (await import("./messages.fr")).fr : (await import("./messages.en")).en);
}

export function language(): Language {
  return typeof document !== "undefined" && document.documentElement.lang.toLowerCase().startsWith("fr") ? "fr" : "en";
}

/** The text of a key that may not exist (a state or a name the server gives), or undefined. */
export function known(key: string, lang: Language = language()): string | undefined {
  const all = texts[lang] ?? texts.en;
  return all && Object.hasOwn(all, key) ? all[key as MessageKey] : undefined;
}

/** The text with its values. « (s) » agrees with the number just before it, or with the first one when none comes before: « 1 fichier », « 3 fichiers ». */
export function translate(lang: Language, key: MessageKey, ...values: (string | number)[]): string {
  const text = known(key, lang) ?? key;
  if (!values.length) return text;
  let next = 0;
  let count = howMany(values.find((value) => howMany(value) !== null));
  return text.replace(/\{\}|(?<=\p{L})\(s\)/gu, (found) => {
    if (found === "(s)") return count === null ? found : (lang === "fr" ? count >= 2 : count !== 1) ? "s" : "";
    if (next >= values.length) return found;
    const value = values[next++];
    count = howMany(value) ?? count;
    return String(value);
  });
}

/** The number a value says, written « 1 234 » or not; null for a name or a size. */
function howMany(value: string | number | undefined): number | null {
  if (typeof value === "number") return value;
  return typeof value === "string" && /^\d[\d\s,.]*$/u.test(value) ? Number(value.replace(/[\s,.]/gu, "")) : null;
}

export function t(key: MessageKey, ...values: (string | number)[]): string {
  return translate(language(), key, ...values);
}
