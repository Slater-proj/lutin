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

export function translate(lang: Language, key: MessageKey, ...values: (string | number)[]): string {
  let text = known(key, lang) ?? key;
  for (const value of values) {
    text = text.replace("{}", String(value));
  }
  return text;
}

export function t(key: MessageKey, ...values: (string | number)[]): string {
  return translate(language(), key, ...values);
}
