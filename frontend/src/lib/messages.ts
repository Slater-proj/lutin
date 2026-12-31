// The texts of the interface, in the language of the page (`<html lang>`, written by the server). Each language is a file of its own (messages.en.ts,
// messages.fr.ts): the page fetches its own before anything is drawn (main.ts), never both.
import type { en } from "./messages.en";

export type MessageKey = keyof typeof en;
export type Language = "en" | "fr";
type Texts = Record<MessageKey, string>;

const texts: Partial<Record<Language, Texts>> = {};

export function setTexts(lang: Language, read: Texts): void {
  texts[lang] = lang === "fr" ? (Object.fromEntries(Object.entries(read).map(([key, text]) => [key, frenchSpaces(text)])) as Texts) : read;
}

/** French sets a space before « : ; ! ? » and inside its quotes, and a line never breaks there. The texts are written with ordinary spaces; they are made
 *  unbreakable here, once for all of them. Nothing is added: an address, a time or a word of code has no space before its colon. */
export function frenchSpaces(text: string): string {
  return text.replace(/ (?=[:;!?»%](?![^\s.,;:!?…)\]}»]))/g, "\u00a0").replace(/« /g, "«\u00a0");
}

/** A text of the server, laid out as the texts of the page are. */
export const typeset = (text: string): string => (language() === "fr" ? frenchSpaces(text) : text);

/** A number as the language writes it: « 24 576 » and « 54,2 » in French, “24,576” and “54.2” in English. An identifier (a port) is given to the texts as
 *  a string instead. */
export function formatNumber(value: number, lang: Language = language()): string {
  return new Intl.NumberFormat(lang === "fr" ? "fr-FR" : "en-GB").format(value);
}

/** « Image : 3 » in French, “Image: 3” in English. */
export function colon(name: string, value: string | number, lang: Language = language()): string {
  return `${name}${lang === "fr" ? "\u00a0" : ""}: ${value}`;
}

/** A name between the quotes of the language. */
export function quoted(name: string, lang: Language = language()): string {
  return lang === "fr" ? `«\u00a0${name}\u00a0»` : `“${name}”`;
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
    return typeof value === "number" ? formatNumber(value, lang) : value;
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
