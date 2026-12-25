<script lang="ts">
  // What is attached to the next message: a small picture for an image, an icon and the name for a document, each with its button to take it off.
  import { imageUrl } from "../lib/place";
  import Icon from "./Icon.svelte";
  import type { Attachment } from "../lib/attachments";
  import { t, type MessageKey } from "../lib/messages";

  let { attachments, onremove, machine = "" }: { attachments: Attachment[]; onremove: (key: string) => void; machine?: string } = $props();
</script>

{#if attachments.length}
  <ul class="chips" aria-label={t("chat.attached")}>
    {#each attachments as item (item.key)}
      <li class:busy={item.state === "uploading"}>
        {#if item.kind === "image" && item.state === "ready"}
          <img src={imageUrl(machine, item.id)} alt="" width="28" height="28" />
        {:else}
          <Icon name={item.sound ? "aloud" : "file"} size={18} />
        {/if}
        <span class="name">{item.kind === "image" && item.state === "ready" ? t("chat.image") : item.name}</span>
        {#if item.sound}<span class="state" role="status">{t(("voice.attached." + item.sound) as MessageKey)}</span>{:else if item.state === "uploading"}<span class="state">{t("chat.attach_uploading")}</span>{/if}
        <button type="button" class="remove" onclick={() => onremove(item.key)}><Icon name="close" size={14} /><span class="visually-hidden">{t("chat.attach_remove", item.name)}</span></button>
      </li>
    {/each}
  </ul>
{/if}

<style>
  .chips {
    display: flex;
    flex-wrap: wrap;
    gap: var(--space-2);
    width: 100%;
    margin: 0;
    padding: 0;
    list-style: none;
  }

  .chips li {
    display: inline-flex;
    align-items: center;
    gap: var(--space-2);
    max-width: 100%;
    padding: 0.2rem 0.2rem 0.2rem var(--space-2);
    border: 1px solid var(--color-border);
    border-radius: var(--radius-pill);
    background: var(--color-surface-raised);
    font-size: var(--text-sm);
  }

  .chips li.busy {
    opacity: 0.7;
  }

  img {
    border-radius: var(--radius-sm);
    object-fit: cover;
  }

  .name {
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }

  .state {
    color: var(--color-text-muted);
    font-size: var(--text-xs);
  }

  .remove {
    display: inline-flex;
    align-items: center;
    justify-content: center;
    width: 1.75rem;
    height: 1.75rem;
    border: 0;
    border-radius: var(--radius-pill);
    background: transparent;
    color: var(--color-text-muted);
    cursor: pointer;
  }

  .remove:hover {
    background: var(--color-danger-soft);
    color: var(--color-danger);
  }
</style>
