<script lang="ts">
  // The exact passage of a source a chip of the chat cites (2.2 step 6.2): read from GET /api/v1/sources, as the tool `lire_source` reads it.
  // A side panel, not a dialog: the conversation stays readable and usable beside it. It takes the focus when it opens, Escape closes it,
  // and the focus goes back to the chip that opened it.
  import { api } from "../lib/api";
  import { t } from "../lib/messages";
  import { explainError } from "../lib/session_rights";
  import { sourceLabel, sourcePath, type SourceRef } from "../lib/sources";
  import Icon from "./Icon.svelte";

  let { source, conversation, onclose }: { source: SourceRef; conversation: string; onclose: () => void } = $props();

  let text = $state("");
  let problem = $state("");
  let loading = $state(true);
  let heading: HTMLElement | undefined = $state();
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

  $effect(() => {
    heading?.focus();
  });

  function onkeydown(event: KeyboardEvent): void {
    if (event.key === "Escape") {
      event.stopPropagation();
      onclose();
    }
  }
</script>

<!-- svelte-ignore a11y_no_noninteractive_element_interactions -->
<aside class="source-panel" aria-labelledby="source-panel-title" {onkeydown}>
  <header>
    <h2 id="source-panel-title" tabindex="-1" bind:this={heading}>
      <span class="kind">{t("sources.title")}</span>
      <span class="name">{t(label.kind === "file" ? "sources.file" : label.kind === "part" ? "sources.part" : "sources.conversation", label.name)}</span>
    </h2>
    <button type="button" class="close" onclick={onclose}><Icon name="close" size={18} /><span class="visually-hidden">{t("sources.close")}</span></button>
  </header>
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
</aside>

<style>
  .source-panel {
    position: absolute;
    inset-block: 0;
    right: 0;
    z-index: 5;
    display: flex;
    flex-direction: column;
    gap: var(--space-2);
    width: min(30rem, 100%);
    padding: var(--space-4);
    border-left: 1px solid var(--color-border);
    background: var(--color-surface);
    box-shadow: var(--shadow-2);
    animation: slide-in var(--motion-slow) var(--ease-standard);
  }

  /* It comes from the side it stays on: a short slide and a fade, nothing else. */
  @keyframes slide-in {
    from {
      opacity: 0;
      transform: translateX(calc(4 * var(--motion-rise)));
    }
  }

  header {
    display: flex;
    align-items: flex-start;
    justify-content: space-between;
    gap: var(--space-2);
  }

  h2 {
    display: flex;
    flex-direction: column;
    gap: var(--space-1);
    margin: 0;
    font-size: var(--text-lg);
    font-weight: var(--weight-strong);
    line-height: var(--line-tight);
    letter-spacing: var(--tracking-tight);
    overflow-wrap: anywhere;
  }

  h2:focus {
    outline: none;
  }

  h2:focus-visible {
    outline: 2px solid var(--color-focus);
    outline-offset: 2px;
  }

  .kind {
    color: var(--color-accent-text);
    font-size: var(--text-xs);
    letter-spacing: 0.04em;
    text-transform: uppercase;
  }

  .close {
    display: inline-flex;
    flex: none;
    align-items: center;
    justify-content: center;
    width: var(--target);
    height: var(--target);
    border: 0;
    border-radius: var(--radius-pill);
    background: transparent;
    color: var(--color-text-muted);
    cursor: pointer;
    transition: background-color var(--motion-fast) var(--ease-standard), color var(--motion-fast) var(--ease-standard);
  }

  .close:hover {
    background: var(--color-surface-raised);
    color: var(--color-text);
  }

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

  @media (max-width: 600px) {
    .source-panel {
      width: 100%;
      border-left: 0;
    }
  }
</style>
