// The only door to the server: /api/v1, never the French routes (ADR 0002). An error always has a code for the program and a message for the person.
import { readResuming } from "./resume";
import { refusalText } from "./read_only";
import { counted } from "./settle";
import { pageRefused } from "./stale_page.svelte";
import type { TurnEvent } from "./types";

const PREFIX = "/api/v1";
const AGAIN_MS = 300;

function pageToken(): string {
  return document.querySelector<HTMLMetaElement>('meta[name="lutin-token"]')?.content ?? "";
}

export class ApiError extends Error {
  readonly status: number;
  readonly code: string;
  /** The other fields of the error, when a route gives more than its code and message (the checks to approve of a recipe). */
  readonly details: Record<string, unknown>;

  constructor(status: number, code: string, message: string, details: Record<string, unknown> = {}) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.code = code;
    this.details = details;
  }
}

/** Something may have started (a download, an installation): the bar at the top reads again now instead of at its next turn (lib/activity_watch.svelte.ts). */
function acted(method: string, path: string): void {
  if (method !== "GET" && !path.startsWith("/conversations") && !path.startsWith("/approvals") && typeof window !== "undefined") window.dispatchEvent(new Event("lutin-acted"));
}

async function send(method: string, path: string, body: unknown, signal?: AbortSignal, raw = false): Promise<Response> {
  const headers: Record<string, string> = { "X-Token": pageToken() };
  if (body !== undefined) headers["Content-Type"] = "application/json";
  const ask = (): Promise<Response> => fetch(PREFIX + path, { method, headers, body: body === undefined ? undefined : raw ? String(body) : JSON.stringify(body), credentials: "same-origin", signal });
  let response: Response;
  acted(method, path);
  try {
    // A read whose connection is cut is asked once more: a screen asks its parts once, and one of them would stay empty. A change never is: the
    // server may have made it before the cut.
    response = await ask().catch(async (cause: unknown) => {
      if (method !== "GET" || signal?.aborted) throw cause;
      await new Promise((resolve) => setTimeout(resolve, AGAIN_MS));
      return ask();
    });
  } catch (cause) {
    if (cause instanceof DOMException && cause.name === "AbortError") throw cause;
    throw new ApiError(0, "unreachable", "");
  }
  acted(method, path);
  if (!response.ok) throw await failure(response);
  return response;
}

async function failure(response: Response): Promise<ApiError> {
  const answer: unknown = await response.json().catch(() => null);
  const error = (answer as { error?: { code?: unknown; message?: unknown } & Record<string, unknown> } | null)?.error;
  const code = typeof error?.code === "string" ? error.code : "unknown";
  // Lutin restarted since this page was loaded, or this device is no longer paired: loaded again, the page goes on, or asks for a code and says why.
  if (code === "page_token" || code === "no_session") pageRefused();
  // A change refused to a device that only reads says why in the language of the page: every screen shows an error's message as it is.
  return new ApiError(response.status, code, refusalText(code, typeof error?.message === "string" ? error.message : ""), error && typeof error === "object" ? error : {});
}

/** Downloads a file a route answers (a backup): fetched with the page token, then handed to the browser to save under the name the server gives. */
export async function download(path: string, fallbackName: string): Promise<void> {
  const response = await send("GET", path, undefined);
  const disposition = response.headers.get("Content-Disposition") ?? "";
  const name = /filename="([^"]+)"/.exec(disposition)?.[1] ?? fallbackName;
  saveFile(await response.blob(), name);
}

/** Hands a file made here to the browser, to save under this name. */
export function saveFile(content: Blob, name: string): void {
  const url = URL.createObjectURL(content);
  const link = document.createElement("a");
  link.href = url;
  link.download = name;
  document.body.append(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(url), 60000);
}

/** Sends a file as the raw body of a POST (the bytes, not JSON). The name goes in `X-Name`, URL-encoded, for a document. */
export async function upload<T>(path: string, file: Blob, name?: string, signal?: AbortSignal): Promise<T> {
  const headers: Record<string, string> = { "X-Token": pageToken(), "Content-Type": file.type || "application/octet-stream" };
  if (name !== undefined) headers["X-Name"] = encodeURIComponent(name);
  let response: Response;
  try {
    response = await fetch(PREFIX + path, { method: "POST", headers, body: file, credentials: "same-origin", signal });
  } catch (cause) {
    if (signal?.aborted) throw cause;
    throw new ApiError(0, "unreachable", "");
  }
  if (!response.ok) throw await failure(response);
  return (await response.json()) as T;
}

/** Deletes something as the page goes away (a temporary chat that is closed): `keepalive` lets the request finish after the page has gone. Never throws. */
export function forget(path: string): void {
  void fetch(PREFIX + path, { method: "DELETE", headers: { "X-Token": pageToken() }, credentials: "same-origin", keepalive: true }).catch(() => undefined);
}

export async function api<T>(method: "GET" | "POST" | "PUT" | "PATCH" | "DELETE", path: string, body?: unknown): Promise<T> {
  const ask = async (): Promise<T> => (await (await send(method, path, body)).json()) as T;
  return method === "GET" ? counted(ask) : ask(); // what a screen reads as it opens is waited for before it is shown (lib/settle.ts)
}

/** Like `api`, for a file whose hash covers its exact numbers (a memory export: a 1.0 must stay 1.0, which a round trip through JSON.parse and
 *  JSON.stringify would lose): `bodyText` is ready-made JSON, sent as it is, and the answer comes back as the text the server wrote. */
export async function apiRaw(method: "GET" | "POST", path: string, bodyText?: string): Promise<string> {
  return await (await send(method, path, bodyText, undefined, true)).text();
}

/** Sends a message and calls `onEvent` for each event of the answer, until the stream ends. A refusal before the stream throws an ApiError.
 *  `conversation` is the path of the conversation (lib/place.ts): here, or on the paired machine that holds it. A stream of this machine cut
 *  before its end is taken up from its last seq (lib/resume.ts, V2 F-6): nothing missing, nothing twice. */
export async function streamTurn(conversation: string, body: { message?: string; continue?: boolean; model?: string; replace_from?: number; queue?: boolean; images?: string[]; attachments?: { id: string; name: string }[] }, onEvent: (event: TurnEvent) => void, signal?: AbortSignal): Promise<void> {
  await readResuming({ open: () => send("POST", `${conversation}/turns`, body, signal), again: takeUp(conversation, signal), onEvent, signal });
}

/** Follows the answer in progress of a conversation of this machine from its first event (a page reloaded during it), until its end. */
export async function followTurn(conversation: string, onEvent: (event: TurnEvent) => void, signal?: AbortSignal): Promise<void> {
  await readResuming({ open: () => send("GET", `${conversation}/events?since=turn`, undefined, signal), again: takeUp(conversation, signal), onEvent, signal });
}

/** How a cut stream is taken up: only a conversation of this machine has the route (a relay of another machine does not). */
function takeUp(conversation: string, signal?: AbortSignal): ((since: number) => Promise<Response>) | null {
  return conversation.startsWith("/conversations/") ? (since) => send("GET", `${conversation}/events?since=${since}`, undefined, signal) : null;
}
