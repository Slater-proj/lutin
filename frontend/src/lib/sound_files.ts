// The recordings attached to a message: which file is one, and whether it goes as it is or is converted first (lib/wav.ts).

const SENT_AS_THEY_ARE = ["wav", "mp3", "flac"]; // what the server recognises (lutin.speech)
const CONVERTED = ["m4a", "aac", "ogg", "oga", "opus", "weba"]; // what a phone or a messaging app records: the browser decodes it

const extension = (name: string): string => (/\.([a-z0-9]+)$/i.exec(name)?.[1] ?? "").toLowerCase();

export function isSound(file: { type: string; name: string }): boolean {
  return file.type.startsWith("audio/") || [...SENT_AS_THEY_ARE, ...CONVERTED].includes(extension(file.name));
}

export function toConvert(file: { type: string; name: string }): boolean {
  return isSound(file) && !SENT_AS_THEY_ARE.includes(extension(file.name));
}

export function asWav(name: string): string {
  return name.replace(/\.[a-z0-9]+$/i, "") + ".wav";
}

/** Who will answer, as `/speech` and `/attachments` read it: the conversation of this machine, and the model chosen for the next message. */
export function answering(conversation: string, by: { engine: string; model: string } | null): string {
  const query = new URLSearchParams({ ...(conversation ? { conversation } : {}), ...(by ? { engine: by.engine, model: by.model } : {}) }).toString();
  return query ? "?" + query : "";
}
