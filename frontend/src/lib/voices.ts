// The voices that read aloud: those of the device only. A voice whose `localService` is false sends the text to a service on the Internet, so it is never
// used nor offered (Chrome lists some of Google's). The choice, one voice per language and a speed, is kept in this browser.
export interface Voice {
  name: string;
  lang: string;
  voiceURI: string;
  localService: boolean;
  default?: boolean;
}

export interface Choice {
  rate: number;
  voices: Record<string, string>; // language → voiceURI
}

const KEY = "lutin.voice";
export const RATES = [0.75, 1, 1.25, 1.5, 1.75, 2] as const;

export const codeOf = (voice: { lang: string }): string => voice.lang.toLowerCase().split(/[-_]/)[0];

export function readChoice(): Choice {
  try {
    const stored = JSON.parse(localStorage.getItem(KEY) ?? "{}") as Partial<Choice>;
    const voices = Object.fromEntries(Object.entries(stored.voices ?? {}).filter(([, uri]) => typeof uri === "string"));
    return { rate: (RATES as readonly number[]).includes(stored.rate ?? 0) ? (stored.rate as number) : 1, voices };
  } catch {
    return { rate: 1, voices: {} }; // nothing kept, or storage refused (private window)
  }
}

export function keepChoice(choice: Choice): void {
  try {
    localStorage.setItem(KEY, JSON.stringify(choice));
  } catch {
    // it still holds for this page
  }
}

export function canSpeak(): boolean {
  return typeof window !== "undefined" && "speechSynthesis" in window && typeof SpeechSynthesisUtterance !== "undefined";
}

/** The voices of the device, by language then name. */
export function localVoices<T extends Voice>(all: readonly T[]): T[] {
  return all.filter((voice) => voice.localService === true).sort((a, b) => a.lang.localeCompare(b.lang) || a.name.localeCompare(b.name));
}

/** The voice for a language: the one chosen, else the browser's preferred one, else the first; undefined when the device has none for it. */
export function voiceFor<T extends Voice>(all: readonly T[], language: string, choice: Choice): T | undefined {
  const able = localVoices(all).filter((voice) => codeOf(voice) === language);
  return able.find((voice) => voice.voiceURI === choice.voices[language]) ?? able.find((voice) => voice.default) ?? able[0];
}
