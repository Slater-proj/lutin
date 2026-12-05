// The answer stream, kept when the connection drops (V2 F-6, ADR 0027). Every event carries `seq`; a stream cut before its `end` is taken up
// again with GET …/events?since=<last seq>, so that nothing is missing and nothing comes twice. A page reloaded during an answer rejoins it
// with since=turn. Pure apart from the functions it is given, tested in resume.test.ts.
import { lineParser } from "./stream";
import type { StoredMessage, TurnEvent } from "./types";

/** The waits between two tries to take up a cut stream: about fifteen seconds in all, then the page says the stream was lost. */
export const RETRY_WAITS_MS = [500, 1000, 2000, 4000, 8000];

/** Passes each event once, in the order of its seq (an event without seq, from an older server, always passes), and remembers where the
 *  stream is: the last seq, and whether its `end` came. */
export function seqGuard(onEvent: (event: TurnEvent) => void): { accept(event: TurnEvent): void; readonly last: number; readonly ended: boolean } {
  let last = 0;
  let ended = false;
  return {
    accept(event: TurnEvent): void {
      const seq = (event as { seq?: unknown }).seq;
      if (typeof seq === "number") {
        if (seq <= last) return;
        last = seq;
      }
      if (event.type === "end") ended = true;
      onEvent(event);
    },
    get last() {
      return last;
    },
    get ended() {
      return ended;
    },
  };
}

/** Reads a response of JSON lines until it ends. */
export async function readLines(response: Response, onEvent: (event: TurnEvent) => void): Promise<void> {
  const parser = lineParser(onEvent);
  if (!response.body) {
    parser.push(await response.text());
    parser.end();
    return;
  }
  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  for (;;) {
    const { done, value } = await reader.read();
    if (done) break;
    parser.push(decoder.decode(value, { stream: true }));
  }
  parser.push(decoder.decode());
  parser.end();
}

function isAbort(cause: unknown): boolean {
  return cause instanceof DOMException && cause.name === "AbortError";
}

/** Whether a failure is worth a new try: the connection dropped (no answer, or the stream broke), not a refusal of the server. */
function retryable(cause: unknown): boolean {
  const status = (cause as { status?: unknown } | null)?.status;
  return typeof status !== "number" || status === 0 || status >= 500;
}

/**
 * Reads the stream `open()` gives. When it is cut before its `end` (an error while reading, or a stream that stops), `again(since)` takes it
 * up from the last seq, after the waits of RETRY_WAITS_MS. A refusal of `open()` is thrown as it is (the message was not taken). A take-up
 * that ends without error is the server saying the turn is over: no more tries. Without `again` (a conversation of another machine, whose
 * relay has no such route) a cut stream throws as before.
 */
export async function readResuming(options: {
  open: () => Promise<Response>;
  again: ((since: number) => Promise<Response>) | null;
  onEvent: (event: TurnEvent) => void;
  read?: (response: Response, onEvent: (event: TurnEvent) => void) => Promise<void>;
  wait?: (ms: number) => Promise<void>;
  signal?: AbortSignal;
}): Promise<void> {
  const read = options.read ?? readLines;
  const wait = options.wait ?? ((ms: number) => new Promise<void>((done) => setTimeout(done, ms)));
  const guard = seqGuard(options.onEvent);
  const first = await options.open();
  let failure: unknown = null;
  try {
    await read(first, (event) => guard.accept(event));
  } catch (cause) {
    if (isAbort(cause) || !options.again) throw cause;
    failure = cause;
  }
  if (guard.ended || !options.again) return;
  for (const ms of RETRY_WAITS_MS) {
    if (options.signal?.aborted) return;
    await wait(ms);
    try {
      await read(await options.again(guard.last), (event) => guard.accept(event));
      return;
    } catch (cause) {
      if (isAbort(cause)) throw cause;
      failure = cause;
      if (!retryable(cause)) break;
    }
    if (guard.ended) return;
  }
  if (failure !== null) throw failure;
}

/** How many stored messages a page shows while it rejoins an answer: those before the turn (`from`, given by the server), and the person's
 *  message of the turn once it is stored; what the turn stored after it is shown live instead. Without `from` (an older server), all. */
export function rejoinCut(messages: Pick<StoredMessage, "role">[], from: number | null | undefined): number {
  if (typeof from !== "number" || from < 0 || from > messages.length) return messages.length;
  return messages[from]?.role === "user" ? from + 1 : from;
}
