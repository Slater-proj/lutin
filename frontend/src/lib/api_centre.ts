// The API centre (V2 UI-008): what the routes say about where Lutin listens, how a caller proves who it is, the paired devices, the tokens of the
// OpenAI-compatible endpoint and the health of the engine, put in words. Pure functions (tested in api_centre.test.ts); nothing here is a state the server
// did not give.

export interface Device {
  id: string;
  name: string;
  write: boolean;
  seen_at: number;
}

export interface Token {
  id: string;
  name: string;
  created: number;
  expires: number;
  last_used: number | null;
  expired: boolean;
}

/** A token with less than this many days left is shown as ending soon. */
export const SOON_DAYS = 3;
export const MIN_DAYS = 1;
export const MAX_DAYS = 365;

/** How a caller proves who it is at an access level: nothing more than being on the machine, a pairing code, or the identity a proxy gives. */
export function authenticationOf(level: string): "local" | "network" | "proxy" | "unknown" {
  return level === "local" || level === "network" || level === "proxy" ? level : "unknown";
}

/** Paired devices counted by what they may do: one paired for writing sends, approves and changes things, the others only read. */
export function deviceCounts(devices: Device[]): { total: number; writing: number; reading: number } {
  const writing = devices.filter((device) => device.write).length;
  return { total: devices.length, writing, reading: devices.length - writing };
}

/** Whole days left before a token ends (rounded up, never negative); `now` in seconds, like the server's dates. */
export function daysLeft(token: Pick<Token, "expires">, now: number): number {
  return Math.max(0, Math.ceil((token.expires - now) / 86400));
}

/** `expired` once the date is past (the server says so too), `soon` in the last days, else `active`. */
export function tokenState(token: Pick<Token, "expires" | "expired">, now: number): "expired" | "soon" | "active" {
  if (token.expired || token.expires <= now) return "expired";
  return daysLeft(token, now) <= SOON_DAYS ? "soon" : "active";
}

/** The number of days typed for a new token: a whole number from 1 to 365, else null (the server checks again). */
export function parseDays(raw: string): number | null {
  const text = raw.trim();
  if (!/^\d{1,4}$/.test(text)) return null;
  const days = Number(text);
  return days >= MIN_DAYS && days <= MAX_DAYS ? days : null;
}

/** A command that lists the models with a token, to be copied: the token itself is never part of it (the person has it, or shows it once). */
export function exampleCommand(baseUrl: string): string {
  return `curl ${baseUrl}/models -H "Authorization: Bearer <token>"`;
}

/** A date from the server (seconds) as a person reads it; nothing when there is none. */
export function whenText(seconds: number | null, lang: "en" | "fr"): string {
  return seconds === null ? "" : new Date(seconds * 1000).toLocaleString(lang === "fr" ? "fr-FR" : "en-GB", { dateStyle: "medium", timeStyle: "short" });
}
