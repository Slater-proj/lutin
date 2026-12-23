<script lang="ts">
  // The exact passage of a source a chip of the chat cites (2.2 step 6.2): read from GET /api/v1/sources, as the tool `lire_source` reads it.
  // The conversation stays readable and usable beside it (SidePanel); the focus goes back to the chip that opened it.
  import { api } from "../lib/api";
  import { t } from "../lib/messages";
  import { explainError } from "../lib/session_rights";
  import { sourceLabel, sourcePath, type SourceRef } from "../lib/sources";
  import SidePanel from "./SidePanel.svelte";

  let { source, conversation, onclose }: { source: SourceRef; conversation: string; onclose: () => void } = $props();

  let text = $state("");
  let problem = $state("");
  let loading = $state(true);
  const label = $derived(sourceLabel(source.id));

  $effect(() => {
    const asked = sourcePath(source, conversation);
    let current = true;
    loading = true;
    text = "";
    problem = "";
    api<{ id: string; text: string }>("GET", asked)
      .then((read) => {
        if (current) text = read.text;
      })
      .catch((error: unknown) => {
        if (current) problem = explainError(error); // a network failure has no message of its own: never a blank panel
      })
      .finally(() => {
        if (current) loading = false;
      });
    return () => {
      current = false;
    };
  });
</script>

<SidePanel name="source-panel" kind={t("sources.title")} title={t(label.kind === "file" ? "sources.file" : label.kind === "part" ? "sources.part" : "sources.conversation", label.name)} closeLabel={t("sources.close")} {onclose}>
  <p class="id"><code>{source.id}</code>{#if source.from !== undefined || source.to !== undefined}<span>{" · " + t("sources.range", source.from ?? "…", source.to ?? "…")}</span>{/if}</p>
  <p class="help">{t("sources.help")}</p>
  {#if loading}
    <p class="state" role="status">{t("sources.loading")}</p>
  {:else if problem}
    <p class="problem" role="alert">{problem}</p>
  {:else}
    <!-- svelte-ignore a11y_no_noninteractive_tabindex -->
    <pre class="passage" tabindex="0">{text}</pre>
  {/if}
</SidePanel>

<style>
  .id {
    margin: 0;
    color: var(--color-text-muted);
    font-size: var(--text-sm);
    overflow-wrap: anywhere;
  }

  .help,
  .state {
    margin: 0;
    color: var(--color-text-muted);
    font-size: var(--text-sm);
  }

  .problem {
    margin: 0;
    padding: var(--space-2) var(--space-3);
    border: 1px solid var(--color-danger);
    border-radius: var(--radius-md);
    background: var(--color-danger-soft);
  }

  .passage {
    flex: 1;
    min-height: 0;
    margin: 0;
    padding: var(--space-3);
    position: relative; /* the texts hidden for the eyes inside are placed here and scroll with it */
    overflow: auto;
    border-radius: var(--radius-md);
    background: var(--color-code-bg);
    font-family: var(--font-mono);
    font-size: var(--text-sm);
    line-height: var(--line);
    white-space: pre-wrap;
    overflow-wrap: anywhere;
  }
</style>
