<script lang="ts">
  // The changed files of a workspace, each one unfolding on the lines it gained and lost (GET /ephemeral-workspaces/{id}/diff, read when it opens).
  import { api } from "../lib/api";
  import { t } from "../lib/messages";
  import { explainError } from "../lib/session_rights";
  import Diff from "./Diff.svelte";

  let { workspace, files, note = "" }: { workspace: string; files: string[]; note?: string } = $props();

  type Change = { text: string; readable: boolean } | { problem: string };
  let read = $state<Record<string, Change>>({});

  async function open(event: Event, path: string): Promise<void> {
    if (!(event.currentTarget as HTMLDetailsElement).open || (read[path] && !("problem" in read[path]))) return;
    try {
      read[path] = await api<{ text: string; readable: boolean }>("GET", `/ephemeral-workspaces/${encodeURIComponent(workspace)}/diff?path=${encodeURIComponent(path)}`);
    } catch (cause) {
      read[path] = { problem: explainError(cause) };
    }
  }
</script>

<div class="files">
  {#each files as path (path)}
    {@const change = read[path]}
    <details ontoggle={(event) => void open(event, path)}>
      <summary><code>{path}</code>{#if note}{" "}<span>({note})</span>{/if}</summary>
      {#if !change}<p>{t("diag.loading")}</p>
      {:else if "problem" in change}<p role="alert">{change.problem}</p>
      {:else if !change.readable}<p>{t("team.diff_unreadable")}</p>
      {:else}<!-- svelte-ignore a11y_no_noninteractive_tabindex --><pre tabindex="0" aria-label={path}><Diff text={change.text} /></pre>{/if}
    </details>
  {/each}
</div>

<style>
  .files {
    display: flex;
    flex-direction: column;
    gap: var(--space-1);
    min-width: 0;
  }

  summary {
    font-size: var(--text-sm);
    cursor: pointer;
  }

  summary span,
  p {
    color: var(--color-text-muted);
    font-size: var(--text-sm);
  }

  pre {
    max-height: 26rem;
    margin: var(--space-2) 0;
    padding: var(--space-2) var(--space-3);
    overflow: auto;
    border: 1px solid var(--color-border);
    border-radius: var(--radius-sm);
    background: var(--color-code-bg);
    font-size: var(--text-xs);
  }
</style>
