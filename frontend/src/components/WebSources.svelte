<script lang="ts">
  // The web pages under an answer: the ones it cites, with the number written in the text; or, when it cites none, the ones Lutin read,
  // and it says so. Each opens what was read of the page (SourcePanel). The figures of the answer that no page holds are named: a small model
  // makes up a date as easily as it copies one.
  import Icon from "./Icon.svelte";
  import { t } from "../lib/messages";
  import { siteOf, unreadFigures, webCited, type WebSource } from "../lib/web_sources";
  import type { Block } from "../lib/turn";

  let { blocks, asked, onopen }: { blocks: Block[]; asked?: () => string; onopen: (source: WebSource) => void } = $props();

  const found = $derived(webCited(blocks));
  const pages = $derived((found.cited.length ? found.cited : found.others).slice(0, 12));
  const unread = $derived(unreadFigures(blocks, asked ?? (() => "")));
</script>

{#if pages.length}
  <div class="web-sources">
    <p class="label" id={`web-sources-${pages[0].n}`}>{t(found.cited.length ? "sources.web_cited" : "sources.web_uncited")}</p>
    <ul aria-label={t(found.cited.length ? "sources.web_cited" : "sources.web_uncited")}>
      {#each pages as page (page.n)}
        <li>
          <button type="button" class="page" title={page.url} onclick={() => onopen(page)}>
            <span class="n">{page.n}</span><span class="names"><span class="title">{page.title || siteOf(page.url)}</span><span class="site">{siteOf(page.url)}</span></span>
          </button>
        </li>
      {/each}
    </ul>
    {#if unread.length}<p class="unread"><Icon name="info" size={14} /> <span>{t("sources.web_unread_figures")} <b>{unread.join(" · ")}</b></span></p>{/if}
  </div>
{/if}

<style>
  .web-sources {
    display: flex;
    flex-direction: column;
    gap: var(--space-1);
    min-width: 0;
  }

  .label {
    margin: 0;
    color: var(--color-text-muted);
    font-size: var(--text-xs);
  }

  .unread {
    display: flex;
    gap: var(--space-1);
    margin: 0;
    color: var(--color-text-muted);
    font-size: var(--text-xs);
  }

  .unread b {
    color: var(--color-text);
    font-weight: 600;
  }

  ul {
    display: flex;
    gap: var(--space-2);
    margin: 0;
    padding: 2px 2px var(--space-1);
    overflow-x: auto;
    list-style: none;
    scrollbar-width: thin;
  }

  .page {
    display: flex;
    align-items: center;
    gap: var(--space-2);
    width: 13rem;
    min-height: 2.75rem;
    padding: var(--space-1) var(--space-3) var(--space-1) var(--space-2);
    border: 1px solid var(--color-border);
    border-radius: var(--radius-md);
    background: var(--color-surface);
    color: var(--color-text);
    font: inherit;
    text-align: left;
    cursor: pointer;
    transition: border-color var(--motion-fast) var(--ease-standard), background-color var(--motion-fast) var(--ease-standard);
  }

  .page:hover {
    border-color: var(--color-accent);
    background: var(--color-accent-soft);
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

  .names {
    display: flex;
    flex-direction: column;
    min-width: 0;
  }

  .title,
  .site {
    overflow: hidden;
    font-size: var(--text-xs);
    line-height: 1.35;
    text-overflow: ellipsis;
    white-space: nowrap;
  }

  .title {
    font-weight: 600;
  }

  .site {
    color: var(--color-text-muted);
  }
</style>
