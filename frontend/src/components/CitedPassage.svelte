<script lang="ts">
  // What Lutin read on a page a report cites, word for word, with the sentence closest to what the report says (lib/web_sources.ts): a help for the
  // eye, not a proof, and the words say so.
  import { t } from "../lib/messages";
  import { closest, siteOf, type WebSource } from "../lib/web_sources";
  import Icon from "./Icon.svelte";

  let { page, claim, onclose }: { page: WebSource; claim: string; onclose: () => void } = $props();
  const near = $derived(claim ? closest(claim, page.passages) : null);

  function show(node: HTMLElement): void {
    node.scrollIntoView({ block: "nearest" });
  }
</script>

<section class="cited" aria-label={t("research.source", page.n)}>
  <div class="top">
    <span class="n">{page.n}</span>
    {#if page.url}<a href={page.url} target="_blank" rel="noopener noreferrer">{page.title || siteOf(page.url)}</a>{:else}<strong>{page.title}</strong>{/if}
    <button type="button" onclick={onclose}><Icon name="close" size={16} /><span class="visually-hidden">{t("sources.close")}</span></button>
  </div>
  <p class="help">{t(near ? "sources.web_near" : claim ? "sources.web_far" : "sources.web_help")}</p>
  <!-- svelte-ignore a11y_no_noninteractive_tabindex -->
  <div class="passages" tabindex="0" role="region" aria-label={t("sources.web_read")}>
    {#each page.passages as passage, index (index)}
      <p>{#if near?.passage === index}{passage.slice(0, near.from)}<mark use:show>{passage.slice(near.from, near.to)}</mark>{passage.slice(near.to)}{:else}{passage}{/if}</p>
    {/each}
  </div>
</section>

<style>
  .cited {
    display: flex;
    flex-direction: column;
    gap: var(--space-2);
    padding: var(--space-3);
    border: 1px solid var(--color-accent);
    border-radius: var(--radius-lg);
    background: var(--color-surface-raised);
    box-shadow: var(--shadow-2);
    animation: cited-in var(--motion-base) var(--ease-standard);
  }

  @keyframes cited-in {
    from {
      opacity: 0;
      transform: translateY(var(--motion-rise));
    }
  }

  p {
    margin: 0;
  }

  .top {
    display: flex;
    align-items: center;
    gap: var(--space-2);
  }

  .top a,
  .top strong {
    flex: 1;
    min-width: 0;
    overflow-wrap: anywhere;
  }

  .n {
    flex: none;
    min-width: 1.5rem;
    border-radius: var(--radius-pill);
    background: var(--color-accent-soft);
    color: var(--color-accent-text);
    font-size: var(--text-xs);
    font-weight: 650;
    line-height: 1.5rem;
    text-align: center;
  }

  button {
    display: inline-flex;
    flex: none;
    align-items: center;
    justify-content: center;
    width: 2.25rem;
    height: 2.25rem;
    border: 0;
    border-radius: var(--radius-pill);
    background: none;
    color: inherit;
    cursor: pointer;
  }

  button:hover {
    background: var(--color-surface);
  }

  .help {
    color: var(--color-text-muted);
    font-size: var(--text-xs);
  }

  .passages {
    position: relative;
    display: flex;
    flex-direction: column;
    gap: var(--space-2);
    max-height: 13rem;
    padding: var(--space-3);
    overflow: auto;
    border-radius: var(--radius-md);
    background: var(--color-surface);
    font-size: var(--text-sm);
  }

  mark {
    padding: 0.1em 0.2em;
    border-radius: var(--radius-sm);
    background: var(--color-accent-soft);
    color: var(--color-text);
  }
</style>
