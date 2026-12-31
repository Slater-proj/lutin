// What a conversation looks like on screen, built from two sources: the stored messages, and the events of the answer being written.
// Pure functions: no DOM, no network (tested in turn.test.ts).
import { withoutRawCalls } from "./readable";
import { engineFailure, type EngineFailure } from "./engine_failure";
import { t } from "./messages";
import type { Offer } from "./offers";
import { PLACES, type SentTo } from "./outbound";
import type { KeptSaying, StoredMessage, StoredProduced, Task, TurnEvent, TurnState } from "./types";

/** What a tool produced: the images it generated (with where each is saved, when known) and the files it created. */
export interface Produced {
  media: { id: string; path: string }[];
  files: { id: string; name: string; size: number; path: string }[];
}

export type Block =
  | { kind: "text"; text: string }
  | { kind: "thinking"; text: string }
  | { kind: "tool"; name: string; arguments: unknown; result: string | null; produced: Produced }
  | { kind: "notice"; text: string; advice?: Offer[] }
  | { kind: "dry_run"; title: string; detail: string; diff: string }
  /** `refused`: the rule by which the outbound gate let nothing leave, and `refusal` the rest of what it said (components/ConsentCard.svelte). */
  | { kind: "error"; message: string; refused?: string; refusal?: RefusalDetails; engine?: EngineFailure; advice?: Offer[] };

export type RefusalDetails = { rule?: string; place?: string; host?: string; project?: string; preview?: string; engine?: string; model?: string };

/** `index` is the position of the message in the stored conversation: what `replace_from` takes to answer again from it. */
export interface Sent {
  images: string[]; // identifiers: shown through /api/v1/images/{id}
  files: { id: string; name: string }[]; // the documents: downloaded through /api/v1/attachments/{id}
}

export type Item = ({ role: "user"; text: string; index: number; pinned?: boolean; at?: string; versions?: { at: number; count: number } } & Sent) | { role: "assistant"; blocks: Block[]; at?: string; sent?: SentTo; written?: number; unfinished?: boolean; edited?: boolean };

export interface Approval {
  id: string;
  title: string;
  detail: string;
  diff: string;
  reason: string;
  canRemember: boolean; // a command: the « yes » can be kept for this conversation, or always
  suspended?: boolean; // read again after a reload: the automatic approval was suspended (a web read), so the card offers to restore it
}

/** The card of an `approval_request` event: the one the stream sends, and the one a page opened again reads (GET /conversations/{id}/approvals). */
export function approvalOf(event: { id: string; title: string; detail: string; diff: string; reason?: string; can_remember?: boolean; auto_approval_suspended?: boolean }): Approval {
  return { id: event.id, title: event.title, detail: event.detail, diff: event.diff, reason: event.reason ?? "", canRemember: event.can_remember === true, suspended: event.auto_approval_suspended === true };
}

/** The answer being written. */
export interface LiveTurn {
  blocks: Block[];
  status: string;
  approval: Approval | null;
  autoApprovalSuspended: string;
  tasks: Task[];
  tokens: { used: number; total: number } | null;
  tokensPerSecond: number | null;
  title: string | null;
  sent: SentTo | null; // the answer does not come from this machine
  done: boolean;
}

export function newTurn(): LiveTurn {
  return { blocks: [], status: "", approval: null, autoApprovalSuspended: "", tasks: [], tokens: null, tokensPerSecond: null, title: null, sent: null, done: false };
}

/** The farthest place an answer was asked to: one request that left counts, whatever the others did. */
function farthest(known: SentTo | null | undefined, sent: SentTo): SentTo {
  return known && PLACES.indexOf(known.place) > PLACES.indexOf(sent.place) ? known : sent;
}

function appended(blocks: Block[], kind: "text" | "thinking", text: string): Block[] {
  const last = blocks[blocks.length - 1];
  if (last && last.kind === kind) {
    return [...blocks.slice(0, -1), { kind, text: last.text + text }];
  }
  return [...blocks, { kind, text }];
}

const nothing = (): Produced => ({ media: [], files: [] });

/** What a tool result carries, in the names of the stored messages (the stream gives the same values under English names). */
export function produced(media: string[] | undefined, mediaFiles: Record<string, string> | undefined, files: StoredProduced[] | undefined): Produced {
  return {
    media: (media ?? []).map((id) => ({ id, path: mediaFiles?.[id] ?? "" })),
    files: (files ?? []).map((file) => ({ id: file.id, name: file.nom, size: file.taille ?? 0, path: file.chemin ?? "" })),
  };
}

/** The same blocks without one produced image or file (after it was deleted): every block that shows it. */
export function withoutProduced(blocks: Block[], kind: "media" | "files", id: string): Block[] {
  return blocks.map((block) =>
    block.kind === "tool" ? { ...block, produced: { ...block.produced, [kind]: (block.produced[kind] as { id: string }[]).filter((entry) => entry.id !== id) } } : block,
  );
}

function withResult(blocks: Block[], name: string, text: string, made: Produced): Block[] {
  const index = blocks.findIndex((block) => block.kind === "tool" && block.name === name && block.result === null);
  if (index < 0) {
    return [...blocks, { kind: "tool", name, arguments: null, result: text, produced: made }];
  }
  return blocks.map((block, i) => (i === index && block.kind === "tool" ? { ...block, result: text, produced: made } : block));
}

/** The turn after one more event. Never changes its argument. An event this interface does not know leaves the turn as it is. */
export function applyEvent(turn: LiveTurn, event: TurnEvent): LiveTurn {
  switch (event.type) {
    case "text":
      return { ...turn, status: "", blocks: appended(turn.blocks, "text", event.text) };
    case "thinking":
      return { ...turn, blocks: appended(turn.blocks, "thinking", event.text) };
    case "status":
      return { ...turn, status: event.text };
    case "notice":
      return { ...turn, blocks: [...turn.blocks, { kind: "notice", text: event.text, ...(event.advice?.length ? { advice: event.advice } : {}) }] };
    case "tool_call":
      return { ...turn, status: "", blocks: [...turn.blocks, { kind: "tool", name: event.name, arguments: event.arguments, result: null, produced: nothing() }] };
    case "tool_result":
      return { ...turn, approval: null, blocks: withResult(turn.blocks, event.name, event.text, produced(event.media, event.media_files, event.attached_files)) };
    case "approval_request":
      return { ...turn, approval: approvalOf(event) };
    case "auto_approval_suspended":
      return { ...turn, autoApprovalSuspended: event.reason };
    case "auto_approval_restored":
      return { ...turn, autoApprovalSuspended: "" };
    case "tasks":
      return { ...turn, tasks: event.tasks };
    case "dry_run":
      return { ...turn, blocks: [...turn.blocks, { kind: "dry_run", title: event.title, detail: event.detail, diff: event.diff }] };
    case "error":
      return { ...turn, status: "", blocks: [...turn.blocks, { kind: "error", message: event.error.message, ...(event.error.code === "outbound_refused" ? { refused: event.error.details?.rule, refusal: event.error.details } : event.error.code === "engine_start_failed" ? { engine: engineFailure(event.error.details) } : {}), ...(event.error.advice?.length ? { advice: event.error.advice } : {}) }] };
    case "sent":
      return { ...turn, sent: farthest(turn.sent, { id: event.id, place: event.place, service: event.service, model: event.model, host: event.host }) };
    case "tokens":
      return { ...turn, tokens: { used: event.used, total: event.total } };
    case "speed":
      return { ...turn, tokensPerSecond: event.write_tokens_per_s };
    case "end":
      return { ...turn, status: "", approval: null, title: event.conversation.title, done: true };
    default:
      return turn;
  }
}

/**
 * What to say of an answer that this page did not start, from the state of its turn. A page that did not start a turn does not receive its approval cards:
 * a turn that waits for one would otherwise look like an answer that never comes. Without a state (the server only knows the turn as active), the plain notice.
 * The message never carries a count of seconds: it is read aloud each time it changes.
 */
export function elsewhereNotice(turn: Pick<TurnState, "state"> | undefined, followed = false): "chat.elsewhere" | "chat.elsewhere.followed" | "chat.elsewhere.waiting" | "chat.elsewhere.stalled" | "chat.elsewhere.stopping" {
  if (turn?.state === "waiting_approval") return "chat.elsewhere.waiting";
  if (turn?.state === "stalled") return "chat.elsewhere.stalled";
  if (turn?.state === "cancelled") return "chat.elsewhere.stopping";
  return followed ? "chat.elsewhere.followed" : "chat.elsewhere";
}

/** An answer whose text is being rewritten by the person: what stands above the field, without that text and without what was said of its end. */
export function aboveCorrection(blocks: Block[]): Block[] {
  const last = blocks.map((block) => block.kind).lastIndexOf("text");
  return blocks.filter((block, index) => index !== last && block.kind !== "notice");
}

/** What Lutin said of a problem, as it was shown when it happened. A request that waits for a « yes » has its card by the field: here, one quiet line. */
function saidBlock(said: KeptSaying, last: boolean): Block {
  const offers = said.advice?.length ? { advice: said.advice } : {};
  if (said.kind === "refusal") return { kind: "notice", text: t(last ? "chat.waits_for_yes" : "chat.did_not_leave") };
  if (said.kind === "notice") return { kind: "notice", text: said.text, ...offers };
  return { kind: "error", message: said.text, ...(said.engine ? { engine: engineFailure(said.engine) } : {}), ...offers };
}

/** The problem the conversation stands on: its last request failed, or waits for a « yes ». What was going to be sent next waits too. */
export function standsOn(messages: readonly StoredMessage[]): KeptSaying | null {
  return messages.at(-1)?.said_by_lutin?.filter((said) => said.kind !== "notice").at(-1) ?? null;
}

/** The stored messages as items to show: one item per user message, and one per answer (its text, its reasoning, its tools and their results together). */
export function storedToItems(messages: StoredMessage[]): Item[] {
  const items: Item[] = [];
  let answer: Block[] | null = null;
  const blocksOfAnswer = (): Block[] => {
    if (answer === null) {
      answer = [];
      items.push({ role: "assistant", blocks: answer, at: messages[current]?.ts });
    }
    return answer;
  };
  let current = 0;
  for (const [index, message] of messages.entries()) {
    current = index;
    if (message.role === "user") {
      items.push({ role: "user", text: message.content ?? "", index, pinned: !!message.epingle, at: message.ts, ...(message.versions ? { versions: message.versions } : {}), images: message.images ?? [], files: (message.pieces ?? []).map((piece) => ({ id: piece.id, name: piece.nom })) });
      answer = null;
      // A key typed in the message or in an attached file: the lines that said it was used and not saved open the
      // answer, one per source (ADR 0037).
      for (const line of message.alerte_secret?.split("\n") ?? []) blocksOfAnswer().push({ kind: "notice", text: line });
    } else if (message.role === "assistant") {
      const blocks = blocksOfAnswer();
      const item = items[items.length - 1];
      if (message.sent_to && item.role === "assistant") item.sent = farthest(item.sent, message.sent_to);
      const thought = message.thinking ?? message.reflexion;
      if (thought) blocks.push({ kind: "thinking", text: thought });
      const said = withoutRawCalls(message.content ?? "");
      if (said) blocks.push({ kind: "text", text: said });
      else if (message.content) blocks.push({ kind: "notice", text: t("chat.action_not_run") }); // kept by an earlier version: a call that nobody ran
      if (item.role === "assistant") {
        if (message.content && !message.tool_calls?.length) item.written = index; // the message to correct, or to go on with
        if (message.unfinished && !message.tool_calls?.length) item.unfinished = true;
        if (message.edited) item.edited = true;
      }
      if (message.unfinished && !message.said_by_lutin?.length) blocks.push({ kind: "notice", text: t(`chat.unfinished_${message.unfinished}`) });
      for (const call of message.tool_calls ?? []) {
        blocks.push({ kind: "tool", name: call.function?.name ?? "", arguments: call.function?.arguments ?? null, result: null, produced: nothing() });
      }
    } else if (message.role === "tool") {
      const blocks = blocksOfAnswer();
      const name = message.tool_name ?? "";
      const made = produced(message.medias, message.medias_fichiers, message.fichiers_joints);
      const waiting = blocks.find((block) => block.kind === "tool" && block.result === null && (block.name === name || name === ""));
      if (waiting && waiting.kind === "tool") {
        waiting.result = message.content ?? "";
        waiting.produced = made;
      } else {
        blocks.push({ kind: "tool", name, arguments: null, result: message.content ?? "", produced: made });
      }
      // A secret in the result: its line right under it, outside the folded result (ADR 0037).
      if (message.alerte_secret) {
        const at = waiting ? blocks.indexOf(waiting) + 1 : blocks.length;
        blocks.splice(at, 0, { kind: "notice", text: message.alerte_secret });
      }
    }
    for (const said of message.said_by_lutin ?? []) blocksOfAnswer().push(saidBlock(said, index === messages.length - 1));
  }
  return items;
}
