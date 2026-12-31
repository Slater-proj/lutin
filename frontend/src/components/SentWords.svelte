<script lang="ts">
  // The words of a request, one that left or one that would: read as a conversation when it is one, the raw text one click away.
  import { t, type MessageKey } from "../lib/messages";
  import { readable } from "../lib/outbound";

  let { text, label }: { text: string; label: string } = $props();

  const said = $derived(readable(text));
  const roleOf = (role: string): string => (["system", "tools", "user", "assistant", "tool"].includes(role) ? t(("journal.role." + role) as MessageKey) : role);
</script>

<!-- svelte-ignore a11y_no_noninteractive_tabindex -->
<div class="sent" tabindex="0" role="region" aria-label={label}>
  {#if said}
    {#each said as message, index (index)}
      <div class="message"><p class="role">{roleOf(message.role)}</p><p class="words">{message.text}</p></div>
    {/each}
    <details><summary>{t("journal.raw")}</summary><pre>{text}</pre></details>
  {:else}
    <pre>{text}</pre>
  {/if}
</div>

<style>
  .sent {
    position: relative; /* the texts inside scroll with it */
    display: flex;
    flex: 1;
    flex-direction: column;
    gap: var(--space-3);
    min-height: 8rem;
    padding: var(--space-3);
    overflow: auto;
    border-radius: var(--radius-md);
    background: var(--color-code-bg);
  }

  p,
  pre {
    margin: 0;
  }

  .role {
    color: var(--color-accent-text);
    font-size: var(--text-xs);
    font-weight: var(--weight-strong);
  }

  .words,
  pre {
    font-size: var(--text-sm);
    white-space: pre-wrap;
    overflow-wrap: anywhere;
  }

  pre {
    font-family: var(--font-mono);
  }
</style>
