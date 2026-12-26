// The files attached to the message being written: uploaded as soon as they are added, by a button, a drop or a paste.
import { ApiError, upload } from "./api";
import { explain } from "./explain";
import { kindOf, MAX_DOCUMENTS, MAX_IMAGES, refusal, type Attachment } from "./attachments";
import { t } from "./messages";
import { uploadPath } from "./place";
import { asWav, isSound, toConvert } from "./sound_files";
import { toWav } from "./wav";

export function createAttachments(source: {
  where: () => string; // the machine that holds the conversation: the files go to it
  answering: () => string; // who will answer, for a recording (lib/sound_files.ts)
  fail: (problem: string) => void; // what is said above the field when a file is refused or cannot be sent; "" takes away what was said last
  away: (key: string, done: Partial<Attachment> | null, problem: string) => void; // an upload ended after its message left the screen: what it became, or why it failed
}) {
  let list = $state<Attachment[]>([]);
  let counter = 0;

  /** A recording: as it is to a model that hears, else its words written down on this machine. Converted here when it has to be. */
  async function addSound(file: File, who: string): Promise<{ id: string; name: string; recording: "heard" | "transcribed" }> {
    const send = (one: File) => upload<{ id: string; name: string; recording: "heard" | "transcribed" }>("/attachments" + who, one, one.name);
    const convert = (): Promise<File> => toWav(file, asWav(file.name)).catch(() => Promise.reject(new ApiError(0, "unreadable", t("voice.attach_unreadable", file.name))));
    if (toConvert(file)) return send(await convert());
    return send(file).catch(async (cause: unknown) => {
      if (cause instanceof ApiError && cause.code === "needs_wav") return send(await convert());
      throw cause;
    });
  }

  async function addFiles(files: File[]): Promise<void> {
    if (files.length) source.fail("");
    const [where, who] = [source.where(), source.answering()]; // they all go to the conversation on screen now, whatever is opened during the uploads
    const taken: { key: string; kind: Attachment["kind"]; file: File; sound: boolean }[] = [];
    for (const file of files) {
      const why = refusal(list, file);
      if (why !== null) {
        source.fail(why === "too_many" ? t("chat.attach_too_many", MAX_IMAGES, MAX_DOCUMENTS) : why === "too_big" ? t("chat.attach_too_big", file.name) : t("chat.attach_empty", file.name));
        continue;
      }
      const sound = isSound(file);
      if (sound && where) {
        source.fail(t("voice.attach_elsewhere"));
        continue;
      }
      const kind = kindOf(file);
      const key = "upload-" + ++counter;
      list = [...list, { key, kind, name: file.name, id: "", state: "uploading", ...(sound ? { sound: "listening" as const } : {}) }];
      taken.push({ key, kind, file, sound });
    }
    for (const { key, kind, file, sound } of taken) {
      const shown = (): boolean => list.some((item) => item.key === key);
      try {
        const done: Partial<Attachment> = { state: "ready" };
        if (sound) {
          const kept = await addSound(file, who);
          Object.assign(done, { id: kept.id, name: kept.name, sound: kept.recording });
        } else if (kind === "image") done.id = (await upload<{ id: string }>(uploadPath(where, "images"), file)).id;
        else done.id = (await upload<{ id: string }>(uploadPath(where, "attachments"), file, file.name)).id;
        if (shown()) list = list.map((item) => (item.key === key ? { ...item, ...done } : item));
        else source.away(key, done, "");
      } catch (cause) {
        if (shown()) {
          list = list.filter((item) => item.key !== key);
          source.fail(explain(cause));
        } else source.away(key, null, explain(cause));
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
