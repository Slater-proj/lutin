<script lang="ts">
  // « Back to here » (roadmap F.4): the conversation goes back to before a request, and the files with it. What will happen is read first, file by file;
  // the conversation as it was stays in the list, as a copy.
  import { api } from "../lib/api";
  import { t } from "../lib/messages";
  import { explainError } from "../lib/session_rights";
  import Ask from "./Ask.svelte";

  type Plan = { messages: number; files: { path: string; changed_since: boolean }[]; commands: string[]; lost: number };
  export type Rewound = { copy: string; restored: string[]; skipped: string[]; not_undone: string[] };

  let { conversation, index, ondone, oncancel }: { conversation: string; index: number; ondone: (done: Rewound) => void; oncancel: () => void } = $props();

  let plan = $state<Plan | null>(null);
  let files = $state(true);
  let busy = $state(false);
  let problem = $state("");
  const path = $derived(`/conversations/${encodeURIComponent(conversation)}/rewind`);

  $effect(() => {
    api<Plan>("GET", `${path}?index=${index}`).then((read) => (plan = read), (cause) => (problem = explainError(cause)));
  });

  async function go(): Promise<void> {
    busy = true;
    problem = "";
    try {
      ondone(await api<Rewound>("POST", path, { index, files: files && !!plan?.files.length }));
    } catch (cause) {
      problem = explainError(cause);
    }
    busy = false;
  }
</script>

<Ask title={t("rewind.title")} text={t("rewind.text")} ok={t("rewind.go")} busy={busy || !plan} {problem} onok={go} {oncancel}>
  {#if plan}
    {#if plan.files.length}
      <label class="with-files"><input type="checkbox" bind:checked={files} /> {t("rewind.files", plan.files.length)}</label>
      <ul class:off={!files}>
        {#each plan.files as file (file.path)}<li><code>{file.path}</code>{#if file.changed_since}{" "}<span class="left">{t("rewind.changed_since")}</span>{/if}</li>{/each}
      </ul>
    {:else}
      <p>{t("rewind.no_file")}</p>
    {/if}
    {#if plan.commands.length}
      <p class="left">{t("rewind.commands")}</p>
      <ul>{#each plan.commands as command (command)}<li><code>{command}</code></li>{/each}</ul>
    {/if}
    {#if plan.lost}<p class="left">{t("rewind.lost", plan.lost)}</p>{/if}
  {/if}
</Ask>

<style>
  p,
  ul {
    margin: 0;
    font-size: var(--text-sm);
  }

  ul {
    max-height: 30vh;
    padding-inline-start: var(--space-5);
    overflow: auto;
  }

  ul.off {
    color: var(--color-text-muted);
    text-decoration: line-through;
  }

  code {
    overflow-wrap: anywhere;
  }

  .with-files {
    display: flex;
    align-items: center;
    gap: var(--space-2);
    min-height: var(--target);
    font-weight: 600;
  }

  .left {
    color: var(--color-waiting);
  }
</style>
