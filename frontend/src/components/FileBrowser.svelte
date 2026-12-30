<script lang="ts">
  // The files of a folder of a project: one list for the whole application (src/lutin/folder_files.py). One goes into the folders, finds a file by its name,
  // opens it, changes a text, renames, downloads, deletes (to the trash, with a way back at once). `base`: the list stays under this folder (the one of a
  // conversation). `written`: instead of a folder, the files a conversation wrote elsewhere in the project.
  import { untrack } from "svelte";
  import { api } from "../lib/api";
  import { copyText } from "../lib/clipboard";
  import { above, actionPath, downloadUrl, folderOf, folderPath, showUrl, writtenPath, type Folder, type FolderFile } from "../lib/folder_files";
  import { quoted, t } from "../lib/messages";
  import { explainError } from "../lib/session_rights";
  import Ask from "./Ask.svelte";
  import FileEditor from "./FileEditor.svelte";
  import FileRow from "./FileRow.svelte";
  import Icon from "./Icon.svelte";
  import type { MenuLine } from "./Menu.svelte";

  let { project, base = "", written = "", canChange, tick = 0, empty = t("files.none"), onchanged, onread }: {
    project: string;
    base?: string;
    written?: string;
    /** This device may write. */
    canChange: boolean;
    /** Read again when it moves. */
    tick?: number;
    empty?: string;
    onchanged?: () => void;
    /** How many entries the list has, once read. */
    onread?: (count: number) => void;
  } = $props();

  let here = $state(untrack(() => base));
  let words = $state("");
  let folder = $state<Folder | null>(null);
  let problem = $state("");
  let notice = $state("");
  let gone = $state<{ id: string; name: string } | null>(null); // just deleted: it can come back
  let busy = $state(false);
  let editing = $state("");
  let renaming = $state<FolderFile | null>(null);
  let deleting = $state<FolderFile | null>(null);
  let refused = $state(""); // why the name typed was refused: the question stays

  let sequence = 0;
  async function load(): Promise<void> {
    const mine = ++sequence;
    try {
      const read = await api<Folder>("GET", written ? writtenPath(project, written) : folderPath(project, here, words.trim()));
      if (mine !== sequence) return;
      folder = read;
      problem = "";
      onread?.(read.files.length + read.folders.length);
    } catch (cause) {
      if (mine !== sequence) return;
      folder = null;
      problem = explainError(cause);
    }
  }

  let asked: ReturnType<typeof setTimeout> | undefined;
  $effect(() => {
    void [project, here, written, tick];
    untrack(() => void load());
  });
  $effect(() => () => clearTimeout(asked));

  function search(): void {
    clearTimeout(asked);
    asked = setTimeout(() => void load(), 250);
  }

  function go(path: string): void {
    words = "";
    notice = "";
    gone = null;
    if (here === path) void load();
    here = path;
  }

  async function act(action: () => Promise<void>): Promise<void> {
    if (busy) return;
    busy = true;
    problem = notice = "";
    gone = null;
    try {
      await action();
    } catch (cause) {
      problem = explainError(cause);
    }
    busy = false;
  }

  const openHere = (path: string, reveal = false): Promise<void> =>
    act(async () => {
      const { opened } = await api<{ opened: "file" | "folder" }>("POST", actionPath(project, "open"), { path, reveal });
      if (opened === "folder") notice = t("tools.folder_opened");
    });

  async function rename(file: FolderFile, name: string): Promise<void> {
    if (name === file.name) return void (renaming = null);
    refused = "";
    try {
      await api("POST", actionPath(project, "rename"), { path: file.path, name });
      renaming = gone = null;
      notice = t("files.renamed", name);
      await load();
      onchanged?.();
    } catch (cause) {
      refused = explainError(cause);
    }
  }

  const remove = (file: FolderFile): Promise<void> =>
    act(async () => {
      deleting = null;
      const kept = await api<{ id: string }>("POST", actionPath(project, "delete"), { path: file.path });
      gone = { id: kept.id, name: file.name };
      await load();
      onchanged?.();
    });

  const bringBack = (item: { id: string; name: string }): Promise<void> =>
    act(async () => {
      await api("POST", actionPath(project, "restore"), { id: item.id });
      notice = t("files.back", item.name);
      await load();
      onchanged?.();
    });

  const copyPath = (path: string): Promise<void> =>
    act(async () => {
      await copyText(path);
      notice = t("files.path_copied");
    });

  const full = (file: FolderFile): string => {
    if (!folder) return file.path;
    const root = folder.path ? folder.full_path.slice(0, folder.full_path.length - folder.path.length) : folder.full_path + (folder.full_path.includes("\\") ? "\\" : "/");
    return root + (root.includes("\\") ? file.path.replaceAll("/", "\\") : file.path);
  };
  const opens = $derived(!!folder?.can_open); // with the application of this machine; else in a tab of the browser

  function linesOf(file: FolderFile): MenuLine[] {
    if (file.keys) return [{ label: t("files.copy_path"), icon: "copy", onselect: () => void copyPath(full(file)) }];
    const lines: MenuLine[] = [];
    if (opens) lines.push({ label: t("files.reveal"), icon: "projects", onselect: () => void openHere(file.path, true) }, { label: t("files.open_browser"), icon: "web", onselect: () => void window.open(showUrl(project, file.path), "_blank", "noopener") });
    lines.push({ label: t("files.download"), icon: "download", onselect: () => download(file) }, { label: t("files.copy_path"), icon: "copy", onselect: () => void copyPath(full(file)) });
    if (canChange)
      lines.push(
        { label: t("files.rename"), icon: "pencil", onselect: () => ((refused = ""), (renaming = file)) },
        { separator: true },
        { label: t("files.delete"), icon: "trash", danger: true, onselect: () => (deleting = file) },
      );
    return lines;
  }

  function download(file: FolderFile): void {
    const link = document.createElement("a");
    link.href = downloadUrl(project, file.path);
    link.download = file.name;
    link.click();
  }

  const steps = $derived(above(here, base));
  const nothing = $derived(!!folder && !folder.files.length && !folder.folders.length);
</script>

<div class="files-browser" aria-busy={folder === null && !problem}>
  {#if !written}
    <div class="tools">
      <label class="find"><Icon name="search" size={16} /><span class="visually-hidden">{t("files.search")}</span><input type="search" placeholder={t("files.search")} autocomplete="off" bind:value={words} oninput={search} /></label>
      {#if folder}
        {#if opens}<button type="button" class="button quiet open-folder" disabled={busy} onclick={() => void openHere(here || ".", true)}><Icon name="projects" size={16} />{t("files.open_folder")}</button>
        {:else}<button type="button" class="button quiet open-folder" title={t("files.elsewhere")} onclick={() => void copyPath(folder!.full_path)}><Icon name="copy" size={16} />{t("files.copy_folder")}</button>{/if}
      {/if}
    </div>
    {#if steps.length || words.trim()}
      <nav class="steps" aria-label={t("files.above")}>
        <button type="button" onclick={() => go(base)}>{t(base ? "files.own_folder" : "files.top")}</button>
        {#each steps as step, at (step.path)}<Icon name="right" size={14} />{#if at === steps.length - 1 && !words.trim()}<span aria-current="page">{step.name}</span>{:else}<button type="button" onclick={() => go(step.path)}>{step.name}</button>{/if}{/each}
      </nav>
    {/if}
  {/if}

  {#if problem}<p class="problem" role="alert">{problem}</p>{/if}
  <p class="notice" role="status">{#if gone}{t("files.deleted", gone.name)} <button type="button" class="link" disabled={busy} onclick={() => gone && void bringBack(gone)}>{t("files.undo")}</button>{:else}{notice}{/if}</p>

  {#if folder && !nothing}
    <ul class="entries" aria-label={t("files.title")}>
      {#each folder.folders as inside (inside.path)}
        <li class="folder"><button type="button" onclick={() => go(inside.path)}><Icon name="projects" size={18} /><span>{inside.name}</span><Icon name="right" size={16} /></button></li>
      {/each}
      {#each folder.files as file (file.path)}
        <FileRow name={file.name} size={file.size_bytes} date={file.date} where={words.trim() || written ? folderOf(file.path) : ""} locked={file.keys ? t("files.locked") : ""} href={opens ? "" : showUrl(project, file.path)}
          onopen={opens ? () => void openHere(file.path) : undefined} onedit={canChange && file.text && !file.keys ? () => (editing = file.path) : undefined} lines={linesOf(file)} />
      {/each}
    </ul>
    {#if folder.truncated}<p class="muted">{t(words.trim() ? "files.more_found" : "files.more_inside")}</p>{/if}
  {:else if folder}
    <p class="muted">{words.trim() ? t("files.none_found", words.trim()) : empty}</p>
  {:else if !problem}
    <p class="muted" role="status">{t("projects.reading")}</p>
  {/if}
</div>

{#if editing}<FileEditor {project} path={editing} onclose={() => (editing = "")} onsaved={() => (void load(), onchanged?.())} />{/if}
{#if renaming}
  {@const file = renaming}
  <Ask title={t("files.rename_title")} field={t("files.name")} value={file.name} ok={t("list.ok_rename")} problem={refused} onok={(name) => void rename(file, name)} oncancel={() => (renaming = null)} />
{/if}
{#if deleting}
  {@const file = deleting}
  <Ask title={t("files.delete_title", quoted(file.name))} text={t("files.delete_text")} ok={t("files.delete")} danger onok={() => void remove(file)} oncancel={() => (deleting = null)} />
{/if}

<style>
  .files-browser {
    display: flex;
    flex-direction: column;
    gap: var(--space-2);
    min-width: 0;
  }

  .tools {
    display: flex;
    flex-wrap: wrap;
    gap: var(--space-2);
  }

  .find {
    display: flex;
    flex: 1 1 14rem;
    align-items: center;
    gap: var(--space-2);
    min-height: var(--target);
    padding: 0 var(--space-3);
    border: 1px solid var(--color-border-strong);
    border-radius: var(--radius-md);
    background: var(--color-bg);
    color: var(--color-text-muted);
  }

  .find:focus-within {
    outline: 2px solid var(--color-focus);
    outline-offset: 1px;
  }

  .find input {
    flex: 1;
    min-width: 0;
    min-height: 0;
    padding: 0;
    border: 0;
    outline: none;
    background: transparent;
    color: var(--color-text);
    font: inherit;
  }

  .open-folder {
    display: inline-flex;
    align-items: center;
    gap: var(--space-2);
  }

  .steps {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: var(--space-1);
    color: var(--color-text-muted);
    font-size: var(--text-sm);
  }

  .steps button,
  .link {
    min-height: 2rem;
    padding: 0 var(--space-1);
    border: 0;
    border-radius: var(--radius-sm);
    background: transparent;
    color: var(--color-accent-text);
    font: inherit;
    font-weight: var(--weight-strong);
    cursor: pointer;
  }

  .steps button:hover {
    background: var(--color-accent-soft);
  }

  .link {
    text-decoration: underline;
  }

  .steps span {
    padding: 0 var(--space-1);
    color: var(--color-text);
    font-weight: var(--weight-strong);
    overflow-wrap: anywhere;
  }

  .entries {
    display: flex;
    flex-direction: column;
    gap: 2px;
    margin: 0;
    padding: 0;
    list-style: none;
  }

  .folder button {
    display: flex;
    align-items: center;
    gap: var(--space-2);
    width: 100%;
    min-height: var(--target);
    padding: 0 var(--space-2);
    border: 0;
    border-radius: var(--radius-md);
    background: transparent;
    color: var(--color-text);
    font: inherit;
    font-weight: var(--weight-strong);
    text-align: left;
    cursor: pointer;
  }

  .folder button:hover {
    background: var(--color-surface-raised);
  }

  .folder span {
    flex: 1;
    min-width: 0;
    overflow-wrap: anywhere;
  }

  .folder :global(svg) {
    flex: none;
    color: var(--color-text-muted);
  }

  p {
    margin: 0;
  }

  .muted {
    color: var(--color-text-muted);
    font-size: var(--text-sm);
  }

  .notice {
    color: var(--color-accent-text);
    font-size: var(--text-sm);
  }

  .notice:empty {
    display: none;
  }

  .problem {
    color: var(--color-danger);
  }

  @media (pointer: coarse) {
    .steps button,
    .link {
      min-height: var(--target);
    }
  }
</style>
