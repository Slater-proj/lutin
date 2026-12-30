// What a person wrote in a conversation and has not sent yet: the text of the field, its files and the messages that wait for the end of an answer.
// Each conversation keeps its own while another one, or another screen, is shown; the tab keeps them through a reload (sessionStorage, never sent
// anywhere). Only the fields that are not on screen are here: the Chat takes one when it shows the conversation. Tested in kept_fields.test.ts.
import type { Attachment } from "./attachments";

/** A message already sent that was being rewritten. */
export interface Edit {
  from: number; // its stored position
  said: string; // what it said: the edit is taken up again only on that very message
  draft: string;
  files: Attachment[];
}

export interface Field {
  draft: string;
  files: Attachment[]; // those still being uploaded too: `settle` tells how it ended
  edit: Edit | null;
  queue: string[];
  problem: string; // why a message came back, when it came back while another conversation was shown
}

const KEY = "lutin.unsent";
const MOST = 30; // conversations
const LONGEST = 400_000; // characters of all that the tab keeps: its storage is shared with the rest of the page

/** The name a conversation keeps its field under; "" is the conversation that does not exist yet. */
export const fieldKey = (id: string, machine: string): string => (machine ? machine + "/" + id : id);

/** Two texts in one field, neither lost. */
export const joined = (first: string, second: string): string => (first.trim() && second.trim() ? first + "\n\n" + second : first.trim() ? first : second);

/** Two lists of files in one, each file once. A file still being uploaded keeps its key: its upload is found again by it. */
export function joinedFiles(first: readonly Attachment[], second: readonly Attachment[]): Attachment[] {
  const files = new Map<string, Attachment>();
  for (const file of [...first, ...second]) {
    if (file.state === "ready") files.set(file.kind + ":" + file.id, { ...file, key: "kept-" + file.kind + "-" + file.id });
    else files.set(file.key, file);
  }
  return [...files.values()];
}

const nothing = (): Field => ({ draft: "", files: [], edit: null, queue: [], problem: "" });
const isEmpty = (field: Field): boolean => !field.draft.trim() && !field.files.length && !field.edit && !field.queue.length && !field.problem;
/** What goes through a reload: an upload does not. */
const sent = (files: Attachment[]): Attachment[] => files.filter((file) => file.state === "ready");
const lasting = (field: Field): Field => ({ ...field, files: sent(field.files), edit: field.edit && { ...field.edit, files: sent(field.edit.files) } });

function readBack(storage: Pick<Storage, "getItem"> | null): Map<string, Field> {
  try {
    const kept = JSON.parse(storage?.getItem(KEY) ?? "[]") as [string, Field][];
    return new Map(kept.filter(([key, field]) => typeof key === "string" && typeof field?.draft === "string" && Array.isArray(field.files) && Array.isArray(field.queue)).map(([key, field]) => [key, { ...nothing(), ...field }]));
  } catch {
    return new Map();
  }
}

export function createKeptFields(storage: Pick<Storage, "getItem" | "setItem"> | null) {
  const fields = readBack(storage);

  function put(key: string, field: Field): void {
    fields.delete(key); // the last one written goes last: the oldest are dropped first
    if (!isEmpty(field)) fields.set(key, field);
    while (fields.size > MOST) fields.delete(fields.keys().next().value as string);
    const lines = [...fields].map(([key, field]) => JSON.stringify([key, lasting(field)]));
    let size = lines.reduce((sum, line) => sum + line.length + 1, 1);
    while (lines.length && size > LONGEST) size -= lines.shift()!.length + 1; // still kept by the page, not through a reload
    try {
      storage?.setItem(KEY, "[" + lines.join(",") + "]");
    } catch {
      // no room, or no storage: kept as long as the page
    }
  }

  return {
    /** The field of a conversation, as it is left. */
    keep(key: string, field: Omit<Field, "problem" | "edit"> & { edit?: Edit | null }): void {
      put(key, { draft: field.draft, files: joinedFiles(field.files, []), edit: field.edit ?? null, queue: [...field.queue], problem: "" });
    },
    /** The field of the conversation that comes on screen; it is no longer here afterwards. */
    take(key: string): Field {
      const field = fields.get(key) ?? nothing();
      if (fields.has(key)) put(key, nothing());
      return field;
    },
    /** Gives something back to a conversation that is not on screen, before what it already keeps. */
    giveBack(key: string, back: Partial<Field>): void {
      const now = fields.get(key) ?? nothing();
      put(key, { draft: joined(back.draft ?? "", now.draft), files: joinedFiles(back.files ?? [], now.files), edit: back.edit ?? now.edit, queue: [...now.queue, ...(back.queue ?? [])], problem: back.problem || now.problem });
    },
    /** An upload ended while its conversation was not on screen: the file is ready there (`done`: what it became), or gone and the reason is kept for its return. */
    settle(upload: string, done: Partial<Attachment> | null, problem = ""): void {
      const ended = (files: Attachment[]): Attachment[] => files.flatMap((file) => (file.key !== upload ? [file] : done ? [{ ...file, ...done }] : []));
      for (const [key, field] of [...fields]) {
        if (![...field.files, ...(field.edit?.files ?? [])].some((file) => file.key === upload)) continue;
        put(key, { ...field, files: ended(field.files), edit: field.edit && { ...field.edit, files: ended(field.edit.files) }, problem: problem || field.problem });
      }
    },
    forget(key: string): void {
      put(key, nothing());
    },
  };
}

/** What was typed after the text Enter was pressed on: the words added at its end, or the whole of another text. */
export function typedSince(pressed: string, now: string): string {
  return now.startsWith(pressed) ? now.slice(pressed.length).trimStart() : now;
}

function tabStorage(): Storage | null {
  try {
    return typeof sessionStorage === "undefined" ? null : sessionStorage;
  } catch {
    return null;
  }
}

export const keptFields = createKeptFields(tabStorage());
