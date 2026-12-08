<script lang="ts">
  // A connector the model suggested in the conversation, as a card: what it is, what it needs, why the model thinks it helps, and one link that opens its usual set-up in the store. The model
  // only names the connector (it never plugs one in): the card reads the catalogue, shows nothing if the connector is not in it or is already plugged in, and the set-up asks for the values,
  // tries the connector and allows its read-only tools first, as when a person comes to the store by themselves.
  import { onMount } from "svelte";
  import type { CatalogEntry } from "../lib/catalog";
  import { t, type MessageKey } from "../lib/messages";
  import { needsOf } from "../lib/store";
  import { catalogue, setupLink, type Suggestion } from "../lib/suggestion";

  let { suggestion }: { suggestion: Suggestion } = $props();

  let entry = $state<CatalogEntry | null>(null);

  onMount(() => {
    catalogue().then(
      (entries) => (entry = entries.find((candidate) => candidate.id === suggestion.connector && !candidate.installed) ?? null),
      () => (entry = null), // not readable from here (a paired phone, strict offline mode): the call stays visible above, nothing more is shown
    );
  });
</script>

{#if entry}
  <aside class="suggestion" aria-label={t("store.sg.title")}>
    <div class="head">
      <span class="avatar" aria-hidden="true">{(entry.name.trim()[0] ?? "?").toUpperCase()}</span>
      <div class="who">
        <strong>{entry.name}</strong>
        <span class="muted">{t("store.sg.title")}</span>
      </div>
    </div>
    <p class="text">{entry.description}</p>
    {#if suggestion.reason}<p class="reason"><span class="muted">{t("store.sg.reason")}</span> <q>{suggestion.reason}</q></p>{/if}
    {#if needsOf(entry).length > 0}
      <p class="muted">{t("store.cn.needs")} {needsOf(entry).map((kind) => t(("store.cn.need." + kind) as MessageKey)).join(", ")}</p>
    {/if}
    <div class="actions">
      <a class="button primary" href={setupLink(entry.id)}>{t("store.sg.open")}</a>
      <span class="muted">{t("store.sg.note")}</span>
    </div>
  </aside>
{/if}

<style>
  .suggestion {
    display: flex;
    flex-direction: column;
    gap: var(--space-2);
    max-width: 34rem;
    margin: var(--space-2) 0;
    padding: var(--space-4);
    border: 1px solid var(--color-border);
    border-inline-start: 4px solid var(--color-accent);
    border-radius: var(--radius-lg);
    background: var(--color-surface);
  }

  p {
    margin: 0;
  }

  .head {
    display: flex;
    align-items: center;
    gap: var(--space-3);
  }

  .who {
    display: flex;
    flex-direction: column;
  }

  .avatar {
    display: grid;
    flex: none;
    place-items: center;
    width: 2.5rem;
    height: 2.5rem;
    border-radius: var(--radius-md);
    background: var(--color-accent-soft);
    color: var(--color-accent-text);
    font-weight: 700;
  }

  .muted {
    color: var(--color-text-muted);
    font-size: var(--text-sm);
  }

  .actions {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: var(--space-2) var(--space-3);
  }
</style>
