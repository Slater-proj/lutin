// How numbers are shown to a person. Pure functions (tested in format.test.ts).
import { memoryText } from "./placement";

/** A size in bytes as « 4,7 Go » / « 4.7 GB »: the unit and the decimal mark follow the language. */
export function formatBytes(bytes: number | null | undefined, lang: "en" | "fr"): string {
  if (bytes === null || bytes === undefined || !Number.isFinite(bytes) || bytes < 0) return "";
  const units = lang === "fr" ? ["o", "Ko", "Mo", "Go", "To"] : ["B", "KB", "MB", "GB", "TB"];
  let value = bytes;
  let unit = 0;
  while (value >= 1000 && unit < units.length - 1) {
    value /= 1000;
    unit += 1;
  }
  const digits = unit === 0 || value >= 100 ? 0 : 1;
  const text = value.toFixed(digits);
  return `${lang === "fr" ? text.replace(".", ",") : text} ${units[unit]}`;
}

/** An amount of memory (of the machine, of a graphics card, of a loaded model): « 12 Go » for the card sold as 12 GB, which holds 12 × 2^30 bytes. Files,
 *  downloads and disks are counted in powers of ten (formatBytes), as their makers and the systems write them. */
export function formatMemory(bytes: number | null | undefined, lang: "en" | "fr"): string {
  if (bytes === null || bytes === undefined || !Number.isFinite(bytes) || bytes < 0) return "";
  const mega = bytes < 2 ** 30 * 0.95; // under a gigabyte, « 0,3 Go » says little
  return `${mega ? new Intl.NumberFormat(lang).format(Math.round(bytes / 2 ** 20)) : memoryText(bytes, lang)} ${lang === "fr" ? (mega ? "Mo" : "Go") : mega ? "MB" : "GB"}`;
}

/** The share of a download that is done, 0 to 100, or null while its total is not known. */
export function percent(done: number, total: number): number | null {
  if (!(total > 0)) return null;
  return Math.max(0, Math.min(100, Math.round((done / total) * 100)));
}

/** The day of a date the server wrote (« 2026-12-23T14:05:09 », in this machine's time): « 23 déc. », with the year when it is another one; "" when it is not a date. */
export function formatDay(stamp: string, lang: "en" | "fr", today: Date = new Date()): string {
  const [year, month, day] = stamp.slice(0, 10).split("-").map(Number);
  if (!year || !month || !day) return "";
  return new Date(year, month - 1, day).toLocaleDateString(lang === "fr" ? "fr-FR" : "en-GB", { day: "numeric", month: "short", ...(year === today.getFullYear() ? {} : { year: "numeric" }) });
}

/** A moment the server wrote (« 2026-12-23T14:05:09 », in this machine's time, or seconds since 1970): « 23 déc., 14:05 », in the language of the interface and not
 *  that of the browser. A day alone stays a day; what is not a date is given back as it is. */
export function formatMoment(at: string | number, lang: "en" | "fr", today: Date = new Date()): string {
  if (typeof at === "string" && /^\d{4}-\d{2}-\d{2}$/.test(at)) return formatDay(at, lang, today);
  const when = new Date(typeof at === "number" ? at * 1000 : at.replace(" ", "T"));
  if (Number.isNaN(when.getTime())) return String(at);
  const locale = lang === "fr" ? "fr-FR" : "en-GB";
  const day = when.toLocaleDateString(locale, { day: "numeric", month: "short", ...(when.getFullYear() === today.getFullYear() ? {} : { year: "numeric" }) });
  return `${day}, ${when.toLocaleTimeString(locale, { hour: "2-digit", minute: "2-digit" })}`;
}

/** The first characters of a text, never half of one: an emoji is two units of a string, and `slice` cuts it in two. */
export function firstCharacters(text: string, most: number): string {
  return text.length <= most ? text : [...text.slice(0, 2 * most)].slice(0, most).join("");
}

/** A text on one short line: whole, or cut with « … », `most` characters in all. */
export function shorten(text: string, most: number): string {
  const kept = firstCharacters(text, most);
  return kept === text ? text : firstCharacters(text, most - 1).trimEnd() + "…";
}
