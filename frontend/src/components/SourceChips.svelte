<script lang="ts">
  // The chips of the sources a text cites or a node of the map was written from (2.2 step 6.2): each opens the exact passage beside
  // (components/SourcePanel.svelte). Shared by the chat and the map.
  import { t } from "../lib/messages";
  import { sourceLabel, type SourceRef } from "../lib/sources";
  import Icon from "./Icon.svelte";

  let { refs, nameOf, onopen }: {
    refs: SourceRef[];
    /** The title of a conversation, when the page knows it: read instead of its identifier. */
    nameOf?: (id: string) => string | undefined;
    onopen: (source: SourceRef) => void;
  } = $props();
</script>

{#if refs.length}
  <ul class="sources" aria-label={t("sources.label")}>
    {#each refs as ref (ref.id + ":" + (ref.from ?? "") + ":" + (ref.to ?? ""))}
      {@const label = sourceLabel(ref.id)}
      <li>
        <button type="button" class="chip" data-source={ref.id} title={t("sources.open", ref.id)} onclick={() => onopen(ref)}>
          <Icon name={label.kind === "file" ? "file" : "chat"} size={14} />{t(label.kind === "file" ? "sources.file" : label.kind === "part" ? "sources.part" : "sources.conversation", nameOf?.(ref.id) || label.name)}
        </button>
      </li>
    {/each}
  </ul>
{/if}

<style>
  .sources {
    display: flex;
    flex-wrap: wrap;
    gap: var(--space-1);
    margin: 0;
    padding: 0;
    list-style: none;
  }

  .chip {
    display: inline-flex;
    align-items: center;
    gap: var(--space-1);
    min-height: 2rem;
    padding: 0 var(--space-3) 0 var(--space-2);
    border: 1px solid var(--color-border);
    border-radius: var(--radius-pill);
    background: var(--color-surface);
    color: var(--color-text);
    font: inherit;
    font-size: var(--text-xs);
    cursor: pointer;
    transition: border-color var(--motion-fast) var(--ease-standard), background-color var(--motion-fast) var(--ease-standard);
  }

  .chip :global(svg) {
    color: var(--color-accent-text);
  }

  .chip:hover {
    border-color: var(--color-accent);
    background: var(--color-accent-soft);
  }
</style>
