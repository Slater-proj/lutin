import { describe, expect, it } from "vitest";
import { clock, inserted } from "./dictation.svelte";
import { answering, asWav, isSound, toConvert } from "./sound_files";
import { encodeWav, hasVoice, mixed } from "./wav";

describe("what is dictated goes where the cursor is", () => {
  it("with a space on each side that needs one", () => {
    expect(inserted("", 0, 0, " bonjour ")).toEqual({ text: "bonjour", caret: 7 });
    expect(inserted("Dis à Paul", 5, 5, "demain")).toEqual({ text: "Dis à demain Paul", caret: 12 });
    expect(inserted("Hello.", 5, 5, "you")).toEqual({ text: "Hello you.", caret: 9 });
    expect(inserted("a\n", 2, 2, "b")).toEqual({ text: "a\nb", caret: 3 });
  });

  it("in the place of what is selected", () => {
    expect(inserted("one two three", 4, 7, "2")).toEqual({ text: "one 2 three", caret: 5 });
  });

  it("and the time is written as a clock", () => {
    expect([clock(0), clock(9.9), clock(75), clock(300)]).toEqual(["0:00", "0:09", "1:15", "5:00"]);
  });
});

describe("a recording as speech models read it", () => {
  it("is a WAV file of one voice at 16 kHz", () => {
    const wav = encodeWav(new Float32Array([0, 1, -1, 2]));
    const view = new DataView(wav.buffer);
    expect(new TextDecoder().decode(wav.slice(0, 4)) + new TextDecoder().decode(wav.slice(8, 16))).toBe("RIFFWAVEfmt ");
    expect([view.getUint32(4, true), view.getUint16(22, true), view.getUint32(24, true), view.getUint16(34, true), view.getUint32(40, true)]).toEqual([44, 1, 16000, 16, 8]);
    expect([44, 46, 48, 50].map((at) => view.getInt16(at, true))).toEqual([0, 32767, -32768, 32767]);
  });

  it("mixes its channels", () => {
    expect([...mixed([new Float32Array([1, 0]), new Float32Array([0, 0.5])])]).toEqual([0.5, 0.25]);
  });

  it("is not sent when nobody speaks in it", () => {
    const quiet = new Float32Array(16000).fill(0.001);
    expect(hasVoice(quiet)).toBe(false);
    quiet.fill(0.2, 8000, 9600);
    expect(hasVoice(quiet)).toBe(true);
    expect(hasVoice(new Float32Array(0))).toBe(false);
  });
});

describe("a recording attached", () => {
  const file = (name: string, type = "") => ({ name, type });
  it("is known by its type or its name", () => {
    expect([file("a.mp3"), file("a.WAV"), file("memo.m4a"), file("x", "audio/ogg")].map(isSound)).toEqual([true, true, true, true]);
    expect([file("a.pdf", "application/pdf"), file("mp3"), file("a.mp4", "video/mp4")].map(isSound)).toEqual([false, false, false]);
  });

  it("is converted when the server does not read its kind", () => {
    expect([file("a.mp3"), file("a.flac"), file("memo.m4a"), file("voice", "audio/webm")].map(toConvert)).toEqual([false, false, true, true]);
    expect([asWav("memo.m4a"), asWav("voice")]).toEqual(["memo.wav", "voice.wav"]);
  });

  it("says who will answer", () => {
    expect(answering("", null)).toBe("");
    expect(answering("abc", { engine: "openrouter", model: "a/b:c" })).toBe("?conversation=abc&engine=openrouter&model=a%2Fb%3Ac");
  });
});
