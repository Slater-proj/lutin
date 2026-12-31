// Reading an answer aloud, one at a time in the whole page, with a voice of the device (lib/voices.ts). The text goes piece by piece: a pause stops the
// piece being said and « Resume » says it again from its start, which works the same in every browser (their own pause does not).
import { language, loadTexts, translate, type Language, type MessageKey } from "./messages";
import { languageOf, spoken, type Skipped } from "./spoken_text";
import { canSpeak, localVoices, readChoice, voiceFor } from "./voices";

export const reader = $state<{ voices: SpeechSynthesisVoice[]; key: string; state: "" | "reading" | "paused"; other: string; failed: string }>({
  voices: [], // those of the device; none: the button is not shown
  key: "", // what is being read
  state: "",
  other: "", // the voice used, when the device has none for the language of the text
  failed: "", // what could not be read
});

let pieces: string[] = [];
let at = 0;
let voice: SpeechSynthesisVoice | undefined;
let turn = 0; // the events of what was stopped no longer count
let saying: SpeechSynthesisUtterance | null = null; // held: Chrome forgets the events of one that nothing holds
let watched = false;

/** Called by whoever shows a button: the list of the voices comes a moment after the page. */
export function watchVoices(): void {
  if (watched || !canSpeak()) return;
  watched = true;
  const read = (): void => void (reader.voices = localVoices(speechSynthesis.getVoices()));
  read();
  speechSynthesis.addEventListener?.("voiceschanged", read);
  addEventListener("pagehide", stopReading); // a voice goes on after its page in some browsers
}

function say(): void {
  const mine = ++turn;
  if (at >= pieces.length) return stopReading();
  const words = new SpeechSynthesisUtterance(pieces[at]);
  if (voice) {
    words.voice = voice;
    words.lang = voice.lang;
  }
  words.rate = readChoice().rate;
  words.onend = () => {
    if (mine !== turn) return;
    at += 1;
    say();
  };
  words.onerror = () => {
    if (mine !== turn) return;
    const what = reader.key;
    stopReading();
    reader.failed = what;
  };
  saying = words;
  speechSynthesis.speak(words);
}

/** Reads this text from its start; what was being read stops. */
export async function readAloud(key: string, markdown: string): Promise<void> {
  stopReading();
  const mine = turn;
  const page = language();
  const wanted = languageOf(spoken(markdown, () => "").join(" "), page);
  voice = voiceFor(reader.voices, wanted, readChoice()) ?? voiceFor(reader.voices, page, readChoice()) ?? reader.voices[0];
  if (!voice) return; // never the browser's own choice: it could be a voice on the Internet
  reader.key = key;
  reader.state = "reading";
  reader.other = voice.lang.toLowerCase().startsWith(wanted) ? "" : voice.name;
  const told: Language = wanted === "fr" || wanted === "en" ? wanted : page;
  await loadTexts(told).catch(() => undefined);
  if (mine !== turn) return;
  pieces = spoken(markdown, (what: Skipped) => translate(told, ("voice.skipped." + what) as MessageKey));
  at = 0;
  say();
}

export function pauseReading(): void {
  if (reader.state !== "reading") return;
  turn += 1;
  reader.state = "paused";
  speechSynthesis.cancel();
}

export function resumeReading(): void {
  if (reader.state !== "paused") return;
  reader.state = "reading";
  say();
}

export function stopReading(): void {
  turn += 1;
  if (saying) speechSynthesis.cancel();
  saying = null;
  pieces = [];
  reader.key = reader.state = reader.other = reader.failed = "";
}
