// The files of a project's folder (src/lutin/folder_files.py): what the list shows and where each file is asked for. Pure functions, tested in
// folder_files.test.ts.
import type { IconName } from "../components/Icon.svelte";

export type FolderFile = { path: string; name: string; size_bytes: number; date: number; text: boolean; keys: boolean };
export type Folder = { path: string; full_path: string; folders: { name: string; path: string }[]; files: FolderFile[]; truncated: boolean; can_open: boolean };

const url = (project: string): string => `/projects/${encodeURIComponent(project)}/folder`;

export const folderPath = (project: string, path: string, query = ""): string => `${url(project)}?path=${encodeURIComponent(path)}${query ? "&q=" + encodeURIComponent(query) : ""}`;
export const writtenPath = (project: string, conversation: string): string => `${url(project)}?conversation=${encodeURIComponent(conversation)}`;
export const textPath = (project: string, path = ""): string => `${url(project)}/text${path ? "?path=" + encodeURIComponent(path) : ""}`;
export const actionPath = (project: string, action: "open" | "rename" | "delete" | "restore"): string => `${url(project)}/${action}`;
/** An address of the browser: the file as a download. */
export const downloadUrl = (project: string, path: string): string => `/api/v1${url(project)}/download?path=${encodeURIComponent(path)}`;
/** The same, shown in a tab of this browser (src/lutin/shown_files.py). */
export const showUrl = (project: string, path: string): string => `/open/@${encodeURIComponent(project)}?path=${encodeURIComponent(path)}`;

/** The folders above `path`, from `base` (not above it): what the line over the list leads back to. */
export function above(path: string, base = ""): { name: string; path: string }[] {
  const inside = base && (path === base || path.startsWith(base + "/")) ? path.slice(base.length).replace(/^\//, "") : path;
  const parts = inside.split("/").filter(Boolean);
  return parts.map((name, at) => ({ name, path: [...(base ? [base] : []), ...parts.slice(0, at + 1)].join("/") }));
}

/** The folder a file is in, for a list that mixes several: "" at the root. */
export const folderOf = (path: string): string => path.split("/").slice(0, -1).join("/");

const KINDS: [RegExp, IconName][] = [
  [/\.(html?|xhtml)$/i, "web"],
  [/\.(png|jpe?g|gif|webp|avif|bmp|ico|svg|mp4|webm|mov|mkv)$/i, "eye"],
  [/\.(mp3|wav|ogg|m4a|flac)$/i, "aloud"],
  [/\.(py|js|mjs|ts|tsx|jsx|css|json|ya?ml|toml|c|h|cpp|cs|go|rs|rb|php|sh|ps1|bat|sql|svelte|vue|java|kt|swift|lua|xml)$/i, "code"],
  [/\.(md|txt|log|csv|rtf)$/i, "text"],
];

export const iconOf = (name: string): IconName => KINDS.find(([names]) => names.test(name))?.[1] ?? "file";
