// What one does with a conversation, the same lines wherever it is listed (the Chat, a project): what has no handler is not offered. And the two actions that are
// the same from everywhere: another name or a pin, and the export to a file.
import type { MenuLine } from "../components/Menu.svelte";
import { api } from "./api";
import { exportName, toMarkdown } from "./export";
import { exportHtmlName, toHtml } from "./export_html";
import { language, t } from "./messages";
import { saveText } from "./save_file";
import type { Conversation, ConversationSummary } from "./types";

export type ExportFormat = "md" | "html";
export type ConversationActions = {
  open: () => void;
  rename?: (() => void) | undefined;
  pin?: (() => void) | undefined;
  duplicate?: (() => void) | undefined;
  move?: (() => void) | undefined;
  exportAs?: ((format: ExportFormat) => void) | undefined;
  remove?: (() => void) | undefined;
};

/** `working`: an answer is being written in it, the server refuses to change it until the end. */
export function conversationLines(pinned: boolean, working: boolean, act: ConversationActions): MenuLine[] {
  const lines: MenuLine[] = [{ label: t("list.open"), icon: "chat", onselect: act.open }];
  if (act.rename) lines.push({ label: t("list.rename"), icon: "pencil", disabled: working, onselect: act.rename });
  if (act.pin) lines.push({ label: t(pinned ? "list.unpin" : "list.pin"), icon: "pin", disabled: working, onselect: act.pin });
  if (act.duplicate) lines.push({ label: t("list.duplicate"), icon: "copy", disabled: working, onselect: act.duplicate });
  if (act.move) lines.push({ label: t("list.move"), icon: "projects", disabled: working, onselect: act.move });
  const save = act.exportAs;
  if (save) {
    if (lines.length > 1) lines.push({ separator: true });
    lines.push({ label: t("list.export_md"), icon: "file", onselect: () => save("md") }, { label: t("list.export_html"), icon: "file", onselect: () => save("html") });
  }
  if (act.remove) lines.push({ separator: true }, { label: t("list.delete"), icon: "trash", danger: true, disabled: working, hint: working ? t("list.working") : undefined, onselect: act.remove });
  return lines;
}

export const changeConversation = (id: string, body: { title: string } | { pinned: boolean }): Promise<Conversation> => api<Conversation>("PATCH", `/conversations/${encodeURIComponent(id)}`, body);

export async function exportConversation(id: string, format: ExportFormat): Promise<void> {
  const read = await api<Conversation>("GET", `/conversations/${encodeURIComponent(id)}`);
  const title = read.title || t("chat.untitled");
  const names = { you: t("tools.you"), lutin: "Lutin", tool: t("tools.tool") };
  if (format === "md") saveText(exportName(title, new Date()), toMarkdown(title, read.messages, names));
  else saveText(exportHtmlName(title, new Date()), toHtml(title, read.messages, { ...names, images: t("tools.html_images", "{}") }, language()), "text/html");
}

/** The conversations whose title holds every word. */
export function titled(conversations: ConversationSummary[], words: string): ConversationSummary[] {
  const plain = (text: string): string => text.normalize("NFD").replace(/\p{M}/gu, "").toLowerCase();
  const wanted = plain(words).split(/\s+/).filter(Boolean);
  return conversations.filter((entry) => wanted.every((word) => plain(entry.title || t("chat.untitled")).includes(word)));
}
