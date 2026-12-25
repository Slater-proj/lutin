// The files attached to the message being written: uploaded as soon as they are added, by a button, a drop or a paste.
import { upload } from "./api";
import { explain } from "./explain";
import { kindOf, MAX_DOCUMENTS, MAX_IMAGES, refusal, type Attachment } from "./attachments";
import { t } from "./messages";
import { uploadPath } from "./place";

export function createAttachments(source: {
  where: () => string; // the machine that holds the conversation: the files go to it
  fail: (problem: string) => void; // what is said above the field when a file is refused or cannot be sent
  away: (key: string, id: string, problem: string) => void; // an upload ended after its message left the screen: with its identifier, or why it failed
}) {
  let list = $state<Attachment[]>([]);
  let counter = 0;

  async function addFiles(files: File[]): Promise<void> {
    const where = source.where(); // they all go to the conversation on screen now, whatever is opened during the uploads
    const taken: { key: string; kind: Attachment["kind"]; file: File }[] = [];
    for (const file of files) {
      const why = refusal(list, file);
      if (why !== null) {
        source.fail(why === "too_many" ? t("chat.attach_too_many", MAX_IMAGES, MAX_DOCUMENTS) : why === "too_big" ? t("chat.attach_too_big", file.name) : t("chat.attach_empty", file.name));
        continue;
      }
      const kind = kindOf(file);
      const key = "upload-" + ++counter;
      list = [...list, { key, kind, name: file.name, id: "", state: "uploading" }];
      taken.push({ key, kind, file });
    }
    for (const { key, kind, file } of taken) {
      const shown = (): boolean => list.some((item) => item.key === key);
      try {
        const done = kind === "image" ? await upload<{ id: string }>(uploadPath(where, "images"), file) : await upload<{ id: string; name: string }>(uploadPath(where, "attachments"), file, file.name);
        if (shown()) list = list.map((item) => (item.key === key ? { ...item, id: done.id, state: "ready" } : item));
        else source.away(key, done.id, "");
      } catch (cause) {
        if (shown()) {
          list = list.filter((item) => item.key !== key);
          source.fail(explain(cause));
        } else source.away(key, "", explain(cause));
      }
    }
  }

  return {
    get list() { return list; },
    set list(value: Attachment[]) { list = value; },
    addFiles,
    remove(key: string): void {
      list = list.filter((item) => item.key !== key);
    },
    onPaste(event: ClipboardEvent): void {
      const files = Array.from(event.clipboardData?.files ?? []);
      if (files.length) {
        event.preventDefault(); // a picture or a file pasted is attached; pasted text stays text
        void addFiles(files);
      }
    },
    onDrop(event: DragEvent): void {
      event.preventDefault();
      void addFiles(Array.from(event.dataTransfer?.files ?? []));
    },
  };
}
