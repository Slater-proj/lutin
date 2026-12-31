// Dictation: the page records, this machine writes the words down (POST /speech/transcriptions), and they go in the field where the cursor is. Never sent
// by themselves. The speech recognition of the browser is not used: it sends the voice to a service on the Internet.
import { api, ApiError, upload } from "./api";
import { explain } from "./explain";
import { decode, encodeWav, hasVoice } from "./wav";

/** Why there is nothing to dictate with, or nothing was written. Each one has its sentence (« voice.why.… »). */
export type Why = "nothing_hears" | "insecure" | "unsupported" | "refused" | "no_microphone" | "microphone_busy" | "silence" | "unreadable";
type Step = "idle" | "asking" | "recording" | "writing";

export const LONGEST_S = 300;
const SHORTEST_S = 0.3;

/** `said` put in `text` in the place of what is selected: a space on each side that needs one. `caret`: where to go on typing. */
export function inserted(text: string, start: number, end: number, said: string): { text: string; caret: number } {
  const words = said.trim();
  const before = text.slice(0, start);
  const after = text.slice(end);
  const left = before && !/\s$/.test(before) ? " " : "";
  const right = after && !/^[\s.,;:!?)\]]/.test(after) ? " " : "";
  return { text: before + left + words + right + after, caret: before.length + left.length + words.length };
}

export function clock(seconds: number): string {
  return `${Math.floor(seconds / 60)}:${String(Math.floor(seconds % 60)).padStart(2, "0")}`;
}

function refusedWhy(cause: unknown): Why {
  const name = cause instanceof DOMException ? cause.name : "";
  if (name === "NotAllowedError" || name === "SecurityError") return "refused";
  return name === "NotFoundError" || name === "OverconstrainedError" ? "no_microphone" : "microphone_busy";
}

export function createDictation(source: { answering: () => string; oninsert: (said: string) => void }) {
  let step = $state<Step>("idle");
  let seconds = $state(0);
  let level = $state(0);
  let why = $state<Why | null>(null);
  let problem = $state("");
  let recorder: MediaRecorder | null = null;
  let stream: MediaStream | null = null;
  let meter: AudioContext | null = null;
  let timer = 0;
  let turn = 0; // what was started before a cancel no longer counts
  let asked: AbortController | null = null;

  /** The microphone is given back at once: the mark of the browser that says it is on goes away. */
  function release(): void {
    clearInterval(timer);
    for (const track of stream?.getTracks() ?? []) track.stop();
    void meter?.close().catch(() => undefined);
    stream = meter = recorder = null;
    level = 0;
  }

  function cancel(): void {
    turn += 1;
    asked?.abort();
    if (recorder && recorder.state !== "inactive") recorder.stop();
    release();
    step = "idle";
  }

  function say(reason: Why | null, text = ""): void {
    release();
    step = "idle";
    why = reason;
    problem = text;
  }

  /** How loud it is, drawn beside the time: the person sees that it hears them. */
  function watch(from: MediaStream): void {
    const began = performance.now();
    let read = (): number => 0;
    try {
      meter = new AudioContext();
      const gauge = meter.createAnalyser();
      gauge.fftSize = 512;
      meter.createMediaStreamSource(from).connect(gauge);
      const wave = new Float32Array(gauge.fftSize);
      read = () => {
        gauge.getFloatTimeDomainData(wave);
        return Math.min(1, Math.sqrt(wave.reduce((sum, value) => sum + value * value, 0) / wave.length) * 6);
      };
    } catch {
      // without a gauge the time alone moves
    }
    timer = window.setInterval(() => {
      seconds = (performance.now() - began) / 1000;
      level = read();
      if (seconds >= LONGEST_S) finish();
    }, 100);
  }

  async function start(): Promise<void> {
    const mine = ++turn;
    why = null;
    problem = "";
    if (!window.isSecureContext) return say("insecure");
    if (!navigator.mediaDevices?.getUserMedia || typeof MediaRecorder === "undefined") return say("unsupported");
    step = "asking";
    try {
      const { available } = await api<{ available: boolean }>("GET", "/speech" + source.answering());
      if (mine !== turn) return;
      if (!available) return say("nothing_hears");
    } catch (cause) {
      return mine === turn ? say(null, explain(cause)) : undefined;
    }
    let sound: MediaStream;
    try {
      sound = await navigator.mediaDevices.getUserMedia({ audio: { channelCount: 1, echoCancellation: true, noiseSuppression: true } });
    } catch (cause) {
      return mine === turn ? say(refusedWhy(cause)) : undefined;
    }
    if (mine !== turn) return sound.getTracks().forEach((track) => track.stop()); // cancelled while the browser asked
    stream = sound;
    const pieces: Blob[] = [];
    try {
      const made = new MediaRecorder(sound);
      made.ondataavailable = (event) => void (event.data.size && pieces.push(event.data));
      made.onstop = () => void (mine === turn && write(new Blob(pieces, { type: made.mimeType }), mine));
      made.start();
      recorder = made;
    } catch {
      return say("unsupported");
    }
    seconds = 0;
    step = "recording";
    watch(sound);
  }

  function finish(): void {
    if (step !== "recording") return;
    step = "writing";
    recorder?.stop(); // `onstop` has the whole recording
    clearInterval(timer);
    for (const track of stream?.getTracks() ?? []) track.stop();
  }

  async function write(recording: Blob, mine: number): Promise<void> {
    release();
    step = "writing";
    asked = new AbortController();
    try {
      const samples = await decode(recording);
      if (mine !== turn) return;
      if (samples.length < SHORTEST_S * 16000 || !hasVoice(samples)) return say("silence");
      const { text } = await upload<{ text: string }>("/speech/transcriptions" + source.answering(), new Blob([encodeWav(samples)], { type: "audio/wav" }), undefined, asked.signal);
      if (mine !== turn) return;
      if (!text.trim()) return say("silence");
      step = "idle";
      source.oninsert(text);
    } catch (cause) {
      if (mine !== turn) return;
      if (cause instanceof ApiError && cause.code === "nothing_hears") return say("nothing_hears");
      if (cause instanceof ApiError) say(null, explain(cause));
      else say("unreadable");
    }
  }

  return {
    get step() { return step; },
    get seconds() { return seconds; },
    get level() { return level; },
    get why() { return why; },
    get problem() { return problem; },
    /** The button: starts, or ends the recording and writes it down. */
    press: (): void => void (step === "idle" ? start() : step === "recording" ? finish() : undefined),
    cancel,
    close(): void {
      why = null;
      problem = "";
    },
  };
}
