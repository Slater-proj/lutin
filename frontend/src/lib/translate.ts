// Translating a description without making the person wait: the browser's own translator when it has one (on the device, nothing leaves it), the browser's page translation through the
// `lang` attribute of the text (nothing for Lutin to do), and only on a click, the model of the small tasks. Pure functions and thin wrappers on the browser's API (tested in translate.test.ts).
// The browser's language detector is left out on purpose: it asks for a click too, and a second request for a gesture would spoil the first one (the translator's); the language of a text is known by where it comes from.

/** What `Translator.availability()` answers (Chrome 138 and later, a secure page: https or localhost). */
export type Availability = "available" | "downloadable" | "downloading" | "unavailable";

/** What to offer for a text written in `from`, to a person reading `to`. */
export type Choice =
  | { kind: "none" } // the text is already in the language of the person
  | { kind: "device"; download: boolean } // the browser translates; `download`: its language pack is fetched first, once
  | { kind: "model" }; // the model of the small tasks, asked on a click

/** The main part of a language tag: « fr-CA » and « fr » are the same language here. */
export function baseLanguage(tag: string): string {
  return tag.trim().toLowerCase().split(/[-_]/)[0] ?? "";
}

export function sameLanguage(a: string, b: string): boolean {
  return baseLanguage(a) !== "" && baseLanguage(a) === baseLanguage(b);
}

/** The way to translate: nothing when the languages are the same, the device when the browser can (or can once it has fetched its pack), the model otherwise. `availability` is null when the browser has no translator. */
export function chooseTranslation(from: string, to: string, availability: Availability | null): Choice {
  if (sameLanguage(from, to)) return { kind: "none" };
  if (availability === "available") return { kind: "device", download: false };
  if (availability === "downloadable" || availability === "downloading") return { kind: "device", download: true };
  return { kind: "model" };
}

/** The pieces of a text to translate one after the other (the browser translates in sequence, and a long text blocks the ones behind it): paragraphs first, then sentences, never cut inside a word. */
export function chunks(text: string, max = 1000): string[] {
  const out: string[] = [];
  for (const paragraph of text.split(/\n{2,}/)) {
    if (paragraph.trim() === "") continue;
    if (paragraph.length <= max) {
      out.push(paragraph);
      continue;
    }
    let current = "";
    for (const sentence of paragraph.split(/(?<=[.!?。])\s+/)) {
      if (current !== "" && current.length + sentence.length + 1 > max) {
        out.push(current);
        current = "";
      }
      if (sentence.length > max) {
        for (let at = 0; at < sentence.length; at += max) out.push(sentence.slice(at, at + max));
      } else {
        current = current === "" ? sentence : current + " " + sentence;
      }
    }
    if (current !== "") out.push(current);
  }
  return out;
}

// --- the browser's API (a minimal view of what the page uses) ------------------------------------------------------------------------
interface DeviceTranslator {
  translate(text: string): Promise<string>;
}
interface TranslatorFactory {
  availability(options: { sourceLanguage: string; targetLanguage: string }): Promise<Availability>;
  create(options: { sourceLanguage: string; targetLanguage: string }): Promise<DeviceTranslator>;
}
/** What the page looks at to know what the browser offers; a test passes its own. */
export interface Scope {
  isSecureContext?: boolean;
  Translator?: TranslatorFactory;
}

/** The languages a browser said it does not have: a list of forty cards asks once, and its console is not filled with forty warnings. */
const answers = new WeakMap<TranslatorFactory, Map<string, Promise<Availability | null>>>();

/** Whether the browser can translate `from` to `to` on the device, or null when it has no translator, the page is not a secure one, or the browser does not answer. Reads nothing from the network. */
export async function deviceAvailability(from: string, to: string, scope: Scope = globalThis as Scope): Promise<Availability | null> {
  const factory = scope.Translator;
  if (!factory || scope.isSecureContext === false) return null;
  const asked = answers.get(factory) ?? new Map<string, Promise<Availability | null>>();
  answers.set(factory, asked);
  const pair = baseLanguage(from) + ">" + baseLanguage(to);
  const answer = asked.get(pair) ?? factory.availability({ sourceLanguage: baseLanguage(from), targetLanguage: baseLanguage(to) }).catch(() => null);
  asked.set(pair, answer);
  const found = await answer;
  if (found !== null && found !== "unavailable") asked.delete(pair); // a pack may have come meanwhile: asked again
  return found;
}

const made = new Map<string, Promise<DeviceTranslator>>();

/** Translate on the device. Called from a click: the browser asks for a gesture before it creates a translator (and fetches its pack the first time). A translator is kept for the next text of the same pair. */
export async function deviceTranslate(text: string, from: string, to: string, scope: Scope = globalThis as Scope): Promise<string> {
  const factory = scope.Translator;
  if (!factory) throw new Error("no translator");
  const key = baseLanguage(from) + ">" + baseLanguage(to);
  let translator = made.get(key);
  if (!translator) {
    translator = factory.create({ sourceLanguage: baseLanguage(from), targetLanguage: baseLanguage(to) });
    made.set(key, translator);
    translator.catch(() => made.delete(key)); // a failed creation is tried again at the next click
  }
  const ready = await translator;
  const parts: string[] = [];
  for (const piece of chunks(text)) parts.push(await ready.translate(piece));
  return parts.join("\n\n");
}
