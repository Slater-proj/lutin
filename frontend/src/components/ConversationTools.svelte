<script lang="ts" module>
  export const PARTS = ["files", "follow", "share", "more"] as const;
  export type Part = (typeof PARTS)[number];
</script>

<script lang="ts">
  // The panel « This conversation » of the Chat (docs/modernization/PARITY.md, item 12), beside what one reads, in four parts: its files (its folder,
  // and what it wrote elsewhere in the project), what Lutin keeps to follow the work (the plan, the progress sheet, the heartbeat), how to take it out
  // (Markdown, a page, a handover document), and what is rarely needed (evaluation, replay).
  import { onMount } from "svelte";
  import { api, ApiError } from "../lib/api";
  import { copyText } from "../lib/clipboard";
  import { saveText } from "../lib/save_file";
  import { exportName, toMarkdown, type ExportedMessage } from "../lib/export";
  import { exportHtmlName, toHtml } from "../lib/export_html";
  import { language, t, type MessageKey } from "../lib/messages";
  import { imageUrl, producedFileUrl, shownFileUrl } from "../lib/place";
  import { addressOf } from "../lib/projects_page";
  import { replayLink } from "../lib/diagnostics";
  import Ask from "./Ask.svelte";
  import FileBrowser from "./FileBrowser.svelte";
  import FileRow from "./FileRow.svelte";
  import HeartbeatPanel from "./HeartbeatPanel.svelte";
  import Icon, { type IconName } from "./Icon.svelte";
  import SidePanel from "./SidePanel.svelte";
  import StructuredPlan from "./StructuredPlan.svelte";

  type Memory = { mode: string; own_mode: string | null; general_mode: string; text: string; measure: { lines: number; tokens: number; level: string; warning: string }; first_request: string | null };
  type Created = { id: string; kind: string; name: string; path: string; size_bytes: number; date: number };
  type Place = { project: string; path: string; exists: boolean };

  let { conversation, title, messages, canConfigure, canChange, temporary = false, tick = 0, part = $bindable("files"), onchanged, onclose }: {
    conversation: string;
    title: string;
    messages: ExportedMessage[];
    canConfigure: boolean;
    canChange: boolean; // this device may write: a file is changed, renamed, deleted from here
    temporary?: boolean; // a chat that is not kept: nothing is exported for evaluation
    tick?: number; // moves at the end of each answer: what it wrote is read again
    part?: Part;
    onchanged?: () => void;
    onclose: () => void;
  } = $props();

  const ICONS: Record<Part, IconName> = { files: "file", follow: "list", share: "download", more: "more" };
  let outside = $state<Created[]>([]); // made by this conversation, in no project (the images of ComfyUI)
  let elsewhere = $state(0); // how many files it wrote in the project, out of its own folder
  let deletingFile = $state<Created | null>(null);
  let where = $state(""); // the part where the last notice or problem belongs, so that it is shown next to the button that was pressed

  let memory = $state<Memory | null>(null);
  let sheet = $state("");
  let editing = $state(false);
  let deleting = $state(false);
  let handover = $state("");
  let own = $state<Place | null | undefined>(undefined); // its folder in its project; undefined: not read yet
  let canOpen = $state(false);
  let busy = $state(false);
  let notice = $state("");
  let problem = $state("");
  let evaluation = $state<"" | "asking">(""); // the consent of the export for evaluation
  let exported = $state<{ path: string; turns: number; messages: number } | null>(null);

  const base = $derived("/conversations/" + encodeURIComponent(conversation));

  function explain(cause: unknown): string {
    if (cause instanceof ApiError) return cause.message || (cause.code === "unreachable" ? t("error.unreachable") : t("error.generic", cause.code));
    return t("error.generic", String(cause));
  }

  async function act(action: () => Promise<void>, part = ""): Promise<void> {
    busy = true;
    problem = "";
    notice = "";
    where = part;
    try {
      await action();
    } catch (cause) {
      problem = explain(cause);
    }
    busy = false;
  }

  function shown(answer: Memory): void {
    memory = answer;
    sheet = answer.text;
  }

  const saveSheet = (): Promise<void> =>
    act(async () => {
      shown(await api<Memory>("PATCH", base + "/memory", { sheet }));
      editing = false;
      notice = t("web.saved");
    });
  const deleteSheet = (): Promise<void> =>
    act(async () => {
      shown(await api<Memory>("DELETE", base + "/memory/sheet"));
      deleting = false;
    });
  const writeHandover = (): Promise<void> =>
    act(async () => {
      notice = t("tools.handover_writing");
      handover = (await api<{ text: string }>("POST", base + "/handover", {})).text;
      notice = "";
    });
  const exportForEvaluation = (): Promise<void> =>
    act(async () => {
      exported = await api<{ path: string; turns: number; messages: number }>("POST", "/learning/trajectories", { conversation, consent: true });
      evaluation = "";
    }, "evaluation");
  async function loadFiles(): Promise<void> {
    own = (await api<{ place: Place | null }>("GET", base + "/place")).place;
    if (!canConfigure) return; // the paths of this machine are for its owner
    const folders = await api<{ folders: { path: string; role: string }[]; can_open: boolean }>("GET", base + "/folders");
    canOpen = folders.can_open;
    const made = (await api<{ files: Created[] }>("GET", "/created-files?conversation=" + encodeURIComponent(conversation))).files;
    const root = folders.folders.find((folder) => folder.role === "work")?.path ?? "";
    outside = made.filter((file) => !root || !(file.path.startsWith(root) && /^[\\/]/.test(file.path.slice(root.length))));
  }

  const deleteFile = (file: Created): Promise<void> =>
    act(async () => {
      deletingFile = null;
      const done = await api<{ deleted: number; skipped: string[] }>("POST", "/created-files/delete", { ids: [file.id] });
      notice = done.skipped.length ? done.skipped.join(" ; ") : t("tools.file_deleted");
      await loadFiles();
      onchanged?.();
    }, "files");

  const openOutside = (file: Created): Promise<void> =>
    act(async () => {
      await api("POST", `/created-files/${encodeURIComponent(file.id)}/open-folder`, {});
      notice = t("tools.folder_opened");
    }, "files");

  onMount(() => void api<Memory>("GET", base + "/memory").then(shown, (cause) => (problem = explain(cause))));
  $effect(() => {
    void [conversation, tick];
    loadFiles().catch((cause) => {
      own ??= null;
      problem = explain(cause);
    });
  });

  function onTabKey(event: KeyboardEvent): void {
    const step = event.key === "ArrowRight" ? 1 : event.key === "ArrowLeft" ? -1 : 0;
    if (!step) return;
    event.preventDefault();
    part = PARTS[(PARTS.indexOf(part) + step + PARTS.length) % PARTS.length];
    document.querySelector<HTMLElement>(`#tools-tab-${part}`)?.focus();
  }
</script>

{#snippet said(part: string)}
  {#if where === part}
    {#if problem}<p class="problem" role="alert">{problem}</p>{/if}
    <p class="notice" role="status">{notice}</p>
  {/if}
{/snippet}

<SidePanel fixed name="conversation-tools" panel="side" usual="min(36rem, 94vw)" kind={t("tools.title")} {title} closeLabel={t("tools.close")} {onclose}>
  <div class="tabs" role="tablist" aria-label={t("tools.title")}>
    {#each PARTS as one (one)}
      <button type="button" role="tab" id={"tools-tab-" + one} aria-selected={part === one} aria-controls="tools-body" tabindex={part === one ? 0 : -1} onclick={() => (part = one)} onkeydown={onTabKey}><Icon name={ICONS[one]} size={16} />{t(("tools.part." + one) as MessageKey)}</button>
    {/each}
  </div>
  <div class="body" id="tools-body" role="tabpanel" aria-labelledby={"tools-tab-" + part}>
  {@render said("")}
  {#if part === "files"}
    {#if own !== undefined}
      <div class="part">
        <h3>{t("tools.own_folder")}</h3>
        {#if own?.exists}
          {#key own.path}<FileBrowser project={own.project} base={own.path} {canChange} {tick} empty={t("tools.own_folder_empty")} {onchanged} />{/key}
        {:else}
          <p class="empty">{t(own ? "tools.own_folder_none" : "tools.folders_none")}</p>
        {/if}
      </div>
      {#if own}
        <div class="part" hidden={!elsewhere}>
          <h3>{t("tools.elsewhere")}</h3>
          <FileBrowser project={own.project} written={conversation} {canChange} {tick} onread={(count) => (elsewhere = count)} {onchanged} />
        </div>
      {/if}
      {#if outside.length}
        <div class="part">
          <h3>{t("tools.outside")}</h3>
          <ul class="rows">
            {#each outside as file (file.id)}
              <FileRow name={file.name} size={file.size_bytes} date={file.date} href={file.kind === "image" ? imageUrl("", file.id) : shownFileUrl(conversation, file.id)}
                lines={[
                  { label: t("files.download"), icon: "download", onselect: () => void window.open(file.kind === "image" ? imageUrl("", file.id) : producedFileUrl("", conversation, file.id, file.name), "_blank", "noopener") },
                  ...(canOpen ? [{ label: t("files.reveal"), icon: "projects" as const, onselect: () => void openOutside(file) }] : []),
                  { label: t("files.copy_path"), icon: "copy", onselect: () => void copyText(file.path) },
                  { separator: true },
                  { label: t("files.delete"), icon: "trash", danger: true, onselect: () => (deletingFile = file) },
                ]} />
            {/each}
          </ul>
        </div>
      {/if}
      {@render said("files")}
      <p class="links">{#if own}<a href={addressOf(own.project, "files")}>{t("tools.all_files")}</a><a href={addressOf(own.project, "conversations")}>{t("tools.all_conversations")}</a>{/if}<a href="#/map">{t("tools.project_map")}</a></p>
    {:else}
      <p class="muted" role="status">{t("projects.reading")}</p>
    {/if}
  {:else if part === "follow"}
    <StructuredPlan {conversation} {tick} {canConfigure} />
    {#if memory}
      {#if memory.first_request}<p class="muted">{t("tools.first_request", memory.first_request)}</p>{/if}
    <div class="part">
      <h3>{t("tools.sheet")}</h3>
      <p class="muted">{t("tools.sheet_help")}</p>
      {#if memory.measure.warning}<p class="warn">{memory.measure.warning}</p>{/if}
      {#if editing}
        <label class="visually-hidden" for="sheet-text">{t("tools.sheet")}</label>
        <textarea id="sheet-text" rows="14" bind:value={sheet}></textarea>
        <div class="actions">
          <button type="button" class="button primary" disabled={busy} onclick={saveSheet}>{t("web.save")}</button>
          <button type="button" class="button" onclick={() => ((editing = false), (sheet = memory?.text ?? ""))}>{t("chat.cancel")}</button>
        </div>
      {:else}
        {#if memory.measure.lines}<pre class="sheet">{memory.text}</pre>{:else}<p class="muted">{t("tools.sheet_empty")}</p>{/if}
        <div class="actions">
          <button type="button" class="button" disabled={busy} onclick={() => (editing = true)}>{t("tools.sheet_edit")}</button>
          {#if memory.measure.lines}
            {#if deleting}
              <span>{t("tools.sheet_delete_confirm")}</span>
              <button type="button" class="button danger" disabled={busy} onclick={deleteSheet}>{t("upkeep.delete_yes")}</button>
              <button type="button" class="button" onclick={() => (deleting = false)}>{t("chat.cancel")}</button>
            {:else}
              <button type="button" class="button quiet danger" disabled={busy} onclick={() => (deleting = true)}>{t("tools.sheet_delete")}</button>
            {/if}
          {/if}
        </div>
      {/if}
    </div>
    {/if}
    <HeartbeatPanel {conversation} {canConfigure} />
  {:else if part === "share"}
  <div class="part">
    <h3>{t("tools.export")}</h3>
    <p class="muted">{t("tools.export_help")}</p>
    <div class="actions">
      <button type="button" class="button" disabled={!messages.length} onclick={() => saveText(exportName(title, new Date()), toMarkdown(title, messages, { you: t("tools.you"), lutin: "Lutin", tool: t("tools.tool") }))}>{t("tools.export_md")}</button>
      <button type="button" class="button" data-testid="export-html" disabled={!messages.length} onclick={() => saveText(exportHtmlName(title, new Date()), toHtml(title, messages, { you: t("tools.you"), lutin: "Lutin", tool: t("tools.tool"), images: t("tools.html_images", "{}") }, language()), "text/html")}>{t("tools.export_html")}</button>
    </div>
  </div>

  <div class="part">
    <h3>{t("tools.handover")}</h3>
    <p class="muted">{t("tools.handover_help")}</p>
    <div class="actions">
      <button type="button" class="button" disabled={busy} onclick={writeHandover}>{t("tools.handover_write")}</button>
      {#if handover}
        <button type="button" class="button" onclick={() => copyText(handover).then(() => (notice = t("lutin.copied")))}>{t("tools.copy")}</button>
        <button type="button" class="button" onclick={() => saveText(exportName(t("tools.handover_file") + "-" + title, new Date()), handover)}>{t("tools.save_md")}</button>
      {/if}
    </div>
    {#if handover}<pre class="sheet">{handover}</pre>{/if}
  </div>

  {:else}
  {#if canConfigure && !temporary}
    <div class="part" data-testid="evaluation-export">
      <h3>{t("tools.evaluation")}</h3>
      <p class="muted">{t("tools.evaluation_help")}</p>
      {#if evaluation === "asking"}
        <div class="consent" role="group" aria-label={t("tools.evaluation")}>
          <p>{t("tools.evaluation_consent")}</p>
          <div class="actions">
            <button type="button" class="button primary" disabled={busy} onclick={exportForEvaluation}>{t("tools.evaluation_agree")}</button>
            <button type="button" class="button" onclick={() => (evaluation = "")}>{t("chat.cancel")}</button>
          </div>
        </div>
      {:else}
        <div class="actions">
          <button type="button" class="button" disabled={busy || !messages.length} onclick={() => ((evaluation = "asking"), (exported = null))}>{t("tools.evaluation_button")}</button>
        </div>
      {/if}
      {#if exported}
        <p class="notice" role="status">{t("tools.evaluation_done", exported.path, exported.turns)}</p>
        <p class="muted"><a href="#/memory/learning">{t("tools.evaluation_list")}</a></p>
      {/if}
      {@render said("evaluation")}
    </div>
  {/if}

  <div class="part">
    <h3>{t("tools.replay")}</h3>
    <p class="muted">{t("tools.replay_help")}</p>
    <div class="actions"><a class="button" href={replayLink(conversation)}>{t("tools.replay_open")}</a></div>
  </div>

  {/if}
  </div>
</SidePanel>

{#if deletingFile}
  {@const file = deletingFile}
  <Ask title={t("tools.file_delete_confirm", file.name)} text={t("tools.file_delete_text")} ok={t("files.delete")} danger onok={() => void deleteFile(file)} oncancel={() => (deletingFile = null)} />
{/if}

<style>
  .part {
    display: flex;
    flex-direction: column;
    gap: var(--space-2);
  }

  .part[hidden] {
    display: none;
  }

  .tabs {
    display: flex;
    flex: none;
    gap: var(--space-1);
    padding: var(--space-1);
    border-radius: var(--radius-md);
    background: var(--color-surface-raised);
  }

  .tabs button {
    display: inline-flex;
    flex: 1;
    align-items: center;
    justify-content: center;
    gap: var(--space-2);
    min-height: 2.25rem;
    padding: 0 var(--space-2);
    border: 0;
    border-radius: var(--radius-sm);
    background: transparent;
    color: var(--color-text-muted);
    font: inherit;
    font-size: var(--text-sm);
    font-weight: var(--weight-strong);
    cursor: pointer;
  }

  .tabs button:hover {
    color: var(--color-text);
  }

  .tabs button[aria-selected="true"] {
    background: var(--color-surface);
    box-shadow: var(--shadow-1);
    color: var(--color-accent-text);
  }

  @media (pointer: coarse) {
    .tabs button {
      min-height: var(--target);
    }
  }

  @media (max-width: 26rem) {
    .tabs button {
      flex-direction: column;
      gap: 0;
      font-size: var(--text-xs);
    }
  }

  .body {
    display: flex;
    flex: 1;
    flex-direction: column;
    gap: var(--space-4);
    min-height: 0;
    padding: var(--space-2) 2px var(--space-4);
    position: relative; /* the positioned texts inside (hidden for the eyes) scroll with it, never lengthen an outer area */
    overflow-y: auto;
    scrollbar-width: thin;
  }

  .rows {
    display: flex;
    flex-direction: column;
    gap: 2px;
    margin: 0;
    padding: 0;
    list-style: none;
  }

  .empty {
    padding: var(--space-4);
    border: 1px dashed var(--color-border-strong);
    border-radius: var(--radius-md);
    color: var(--color-text-muted);
    font-size: var(--text-sm);
    text-align: center;
  }

  .links {
    display: flex;
    flex-wrap: wrap;
    gap: var(--space-2) var(--space-4);
    padding-top: var(--space-3);
    border-top: 1px solid var(--color-border);
    font-size: var(--text-sm);
  }

  h3,
  p {
    margin: 0;
  }

  h3 {
    font-size: var(--text-md, 1rem);
  }

  .part + .part {
    padding-top: var(--space-4);
    border-top: 1px solid var(--color-border);
  }

  .muted {
    color: var(--color-text-muted);
    font-size: var(--text-sm);
    overflow-wrap: anywhere;
  }

  .consent {
    display: flex;
    flex-direction: column;
    gap: var(--space-2);
  }

  .notice:empty {
    display: none;
  }

  .notice {
    color: var(--color-accent-text);
  }

  .problem {
    color: var(--color-danger);
  }

  .warn {
    padding: var(--space-2) var(--space-3);
    border-radius: var(--radius-md);
    background: var(--color-warning-soft);
  }

  .sheet {
    margin: 0;
    padding: var(--space-2);
    border-radius: var(--radius-md); /* whole: the panel scrolls, not a box inside it */
    background: var(--color-code-bg);
    font-family: var(--font-mono);
    font-size: var(--text-sm);
    white-space: pre-wrap;
    overflow-wrap: anywhere;
  }

  textarea {
    width: 100%;
    font-family: var(--font-mono);
  }

  .actions {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: var(--space-2);
  }

</style>
