// A recording made or chosen in the page, turned into what every speech model reads: a WAV file, 16 kHz, one voice, 16 bits.
// The browser decodes the sound itself (whatever it can play: WebM, M4A, Ogg…); nothing leaves the page here.

export const RATE = 16000;
/** Under this loudness (of 1), in every tenth of a second, a recording holds no voice: a model asked anyway makes words up. */
const QUIET = 0.006;

/** Several channels heard as one. */
export function mixed(channels: readonly Float32Array[]): Float32Array {
  if (channels.length === 1) return channels[0];
  const out = new Float32Array(channels[0]?.length ?? 0);
  for (const channel of channels) for (let i = 0; i < out.length; i += 1) out[i] += channel[i] / channels.length;
  return out;
}

export function encodeWav(samples: Float32Array, rate = RATE): Uint8Array<ArrayBuffer> {
  const bytes = new Uint8Array(44 + samples.length * 2);
  const view = new DataView(bytes.buffer);
  const text = (at: number, value: string): void => [...value].forEach((letter, i) => view.setUint8(at + i, letter.charCodeAt(0)));
  text(0, "RIFF");
  view.setUint32(4, 36 + samples.length * 2, true);
  text(8, "WAVEfmt ");
  view.setUint32(16, 16, true);
  view.setUint16(20, 1, true); // PCM
  view.setUint16(22, 1, true); // one channel
  view.setUint32(24, rate, true);
  view.setUint32(28, rate * 2, true);
  view.setUint16(32, 2, true);
  view.setUint16(34, 16, true);
  text(36, "data");
  view.setUint32(40, samples.length * 2, true);
  for (let i = 0; i < samples.length; i += 1) {
    const value = Math.max(-1, Math.min(1, samples[i]));
    view.setInt16(44 + i * 2, value < 0 ? value * 0x8000 : value * 0x7fff, true);
  }
  return bytes;
}

/** Is there a sound loud enough to be a voice in it? */
export function hasVoice(samples: Float32Array, rate = RATE): boolean {
  const step = Math.max(1, Math.floor(rate / 10));
  for (let start = 0; start < samples.length; start += step) {
    const end = Math.min(samples.length, start + step);
    let sum = 0;
    for (let i = start; i < end; i += 1) sum += samples[i] * samples[i];
    if (Math.sqrt(sum / (end - start)) > QUIET) return true;
  }
  return false;
}

/** The sound of a recording at 16 kHz, one voice. Throws when the browser cannot read it. */
export async function decode(recording: Blob): Promise<Float32Array> {
  const reader = new OfflineAudioContext(1, 1, RATE); // it gives the sound back at its own rate
  const sound = await reader.decodeAudioData(await recording.arrayBuffer());
  return mixed(Array.from({ length: sound.numberOfChannels }, (_, channel) => sound.getChannelData(channel)));
}

export async function toWav(recording: Blob, name = "recording.wav"): Promise<File> {
  return new File([encodeWav(await decode(recording))], name, { type: "audio/wav" });
}
