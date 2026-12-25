// What a person wrote in a conversation and has not sent yet: the text of the field, its files and the messages that wait for the end of an answer.
// Each conversation keeps its own while another one, or another screen, is shown; the tab keeps them through a reload (sessionStorage, never sent
// anywhere). Only the fields that are not on screen are here: the Chat takes one when it shows the conversation. Tested in kept_fields.test.ts.
import type { Attachment } from "./attachments";

export interface Field {
  draft: string;
  files: Attachment[];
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

/** Two lists of files in one, each file once. A file still being uploaded is left out: nothing would tell this list that it is ready. */
export function joinedFiles(first: readonly Attachment[], second: readonly Attachment[]): Attachment[] {
  const files = new Map<string, Attachment>();
  for (const file of [...first, ...second]) if (file.state === "ready") files.set(file.kind + ":" + file.id, { ...file, key: "kept-" + file.kind + "-" + file.id });
  return [...files.values()];
}

const nothing = (): Field => ({ draft: "", files: [], queue: [], problem: "" });
const isEmpty = (field: Field): boolean => !field.draft.trim() && !field.files.length && !field.queue.length && !field.problem;

function readBack(storage: Pick<Storage, "getItem"> | null): Map<string, Field> {
  try {
    const kept = JSON.parse(storage?.getItem(KEY) ?? "[]") as [string, Field][];
    return new Map(kept.filter(([key, field]) => typeof key === "string" && typeof field?.draft === "string" && Array.isArray(field.files) && Array.isArray(field.queue)));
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
    const lines = [...fields].map((entry) => JSON.stringify(entry));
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
    keep(key: string, field: Omit<Field, "problem">): void {
      put(key, { draft: field.draft, files: joinedFiles(field.files, []), queue: [...field.queue], problem: "" });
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
      put(key, { draft: joined(back.draft ?? "", now.draft), files: joinedFiles(back.files ?? [], now.files), queue: [...now.queue, ...(back.queue ?? [])], problem: back.problem || now.problem });
    },
    forget(key: string): void {
      put(key, nothing());
    },
  };
}

function tabStorage(): Storage | null {
  try {
    return typeof sessionStorage === "undefined" ? null : sessionStorage;
  } catch {
    return null;
  }
}

export const keptFields = createKeptFields(tabStorage());
