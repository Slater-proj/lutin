<script lang="ts">
  // The exact passage of a source a chip of the chat cites (2.2 step 6.2): read from GET /api/v1/sources, as the tool `lire_source` reads it.
  // The conversation stays readable and usable beside it (SidePanel); the focus goes back to the chip that opened it.
  import { api } from "../lib/api";
  import { t } from "../lib/messages";
  import { explainError } from "../lib/session_rights";
  import { sourceLabel, sourcePath, type SourceRef } from "../lib/sources";
  import { closest, siteOf } from "../lib/web_sources";
  import Icon from "./Icon.svelte";
  import SidePanel from "./SidePanel.svelte";

  let { source, conversation, onclose }: { source: SourceRef; conversation: string; onclose: () => void } = $props();

  let text = $state("");
  let problem = $state("");
  let loading = $state(true);
  const label = $derived(sourceLabel(source.id));

  /** The marked sentence comes into view: a page read whole is long. */
  function show(node: HTMLElement): void {
    node.scrollIntoView({ block: "center" });
  }

  const page = $derived(source.web);
  const near = $derived(page && source.claim ? closest(source.claim, page.passages) : null);

  $effect(() => {
    if (page) {
      loading = false; // what was read is already here
      return;
    }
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

<SidePanel name="source-panel" kind={t("sources.title")} title={page ? page.title || siteOf(page.url) : t(label.kind === "file" ? "sources.file" : label.kind === "part" ? "sources.part" : "sources.conversation", label.name)} closeLabel={t("sources.close")} {onclose}>
  {#if page}
    <p class="id"><a href={page.url} target="_blank" rel="noopener noreferrer"><Icon name="web" size={14} />{t("sources.open_page", siteOf(page.url))}</a></p>
    {#each page.summary as line, index (index)}<p class="help">{line}</p>{/each}
    {#if source.claim}<p class="claim"><span class="help">{t("sources.claim")}</span>{source.claim}</p>{/if}
    {#if page.passages.length}
      <p class="help">{t(near ? "sources.web_near" : source.claim ? "sources.web_far" : "sources.web_help")}</p>
      <!-- svelte-ignore a11y_no_noninteractive_tabindex -->
      <div class="passage web" tabindex="0" role="region" aria-label={t("sources.web_read")}>
        {#each page.passages as passage, index (index)}
          <p>{#if near?.passage === index}{passage.slice(0, near.from)}<mark use:show>{passage.slice(near.from, near.to)}</mark>{passage.slice(near.to)}{:else}{passage}{/if}</p>
        {/each}
      </div>
    {:else}
      <p class="help">{t("sources.web_not_read")}</p>
    {/if}
  {:else}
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
  {/if}
</SidePanel>

<style>
  .id {
    margin: 0;
    color: var(--color-text-muted);
    font-size: var(--text-sm);
    overflow-wrap: anywhere;
  }

  .id a {
    display: inline-flex;
    align-items: center;
    gap: var(--space-1);
  }

  .claim {
    display: flex;
    flex-direction: column;
    gap: var(--space-1);
    margin: 0;
    padding-left: var(--space-3);
    border-left: 3px solid var(--color-accent);
  }

  .passage.web {
    display: flex;
    flex-direction: column;
    gap: var(--space-3);
    background: var(--color-code-bg);
    font-family: inherit;
    white-space: normal;
  }

  .passage.web p {
    margin: 0;
  }

  mark {
    padding: 0.1em 0.2em;
    border-radius: var(--radius-sm);
    background: var(--color-accent-soft);
    color: inherit;
    box-shadow: 0 0 0 1px var(--color-accent);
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
