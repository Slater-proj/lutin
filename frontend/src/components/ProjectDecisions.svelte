<script lang="ts">
  // The Decisions list of a project (2.2, ADR 0040): what the person decided, drawn from its conversations and kept through the proposals, with the
  // conversation it comes from, and the ones that were replaced. A candidate waits in Memory › To validate until the person accepts it.
  import { formatDay } from "../lib/format";
  import { onMount } from "svelte";
  import { api, ApiError } from "../lib/api";
  import { language, t } from "../lib/messages";

  type Decision = {
    id: string;
    text: string;
    date: string;
    source: { conversation?: string; first?: number; last?: number };
    replaces?: string;
    replaced_by?: string;
    replaced_on?: string;
  };

  let { id, name }: { id: string; name: string } = $props();

  let items = $state<Decision[] | null>(null);
  let replaced = $state(false);
  let problem = $state("");

  async function load(): Promise<void> {
    problem = "";
    try {
      items = (await api<{ decisions: Decision[] }>("GET", `/projects/${encodeURIComponent(id)}/decisions?replaced=${replaced ? 1 : 0}`)).decisions;
    } catch (cause) {
      items = null;
      problem = cause instanceof ApiError ? cause.message || t("error.generic", cause.code) : t("error.generic", String(cause));
    }
  }

  onMount(() => void load());
</script>

<section class="decisions" aria-labelledby="decisions-title">
  <h3 id="decisions-title">{t("decisions.title")}<span class="visually-hidden"> {name}</span></h3>
  <p class="muted">{t("decisions.intro")}</p>
  <fieldset class="display">
    <legend class="visually-hidden">{t("decisions.show")}</legend>
    <label><input type="radio" name={"decisions-" + id} checked={!replaced} onchange={() => { replaced = false; void load(); }} />{t("decisions.current")}</label>
    <label><input type="radio" name={"decisions-" + id} checked={replaced} onchange={() => { replaced = true; void load(); }} />{t("decisions.replaced")}</label>
  </fieldset>
  {#if problem}<p class="problem" role="alert">{problem}</p>{/if}
  {#if items === null && !problem}
    <p class="muted" role="status">{t("decisions.loading")}</p>
  {:else if items && !items.length}
    <p class="muted">{t(replaced ? "decisions.none_replaced" : "decisions.none")}</p>
  {:else if items}
    <ul class="list">
      {#each items as item (item.id)}
        <li>
          <p class="text">{item.text}</p>
          <p class="meta muted">
            <span>{formatDay(item.date, language())}</span>
            {#if item.replaced_on}<span>{t("decisions.replaced_on", item.replaced_on)}</span>{/if}
            {#if item.replaces}<span>{t("decisions.replaces_one")}</span>{/if}
            {#if item.source.conversation}
              <a href={"#/chat/" + item.source.conversation}>{t("decisions.source")}<span class="visually-hidden"> : {item.text}</span></a>
            {/if}
          </p>
        </li>
      {/each}
    </ul>
  {/if}
</section>

<style>
  .decisions {
    display: flex;
    flex-direction: column;
    gap: var(--space-3);
    padding: var(--space-4);
    border: 1px solid var(--color-border);
    border-radius: var(--radius-lg);
    background: var(--color-surface);
  }

  h3 {
    margin: 0;
    font-size: var(--text-md);
  }

  p {
    margin: 0;
  }

  .display {
    display: flex;
    gap: var(--space-3);
    margin: 0;
    padding: 0;
    border: 0;
  }

  .display label {
    display: inline-flex;
    align-items: center;
    gap: var(--space-1);
    min-height: var(--target);
  }

  .list {
    display: flex;
    flex-direction: column;
    gap: var(--space-2);
    margin: 0;
    padding: 0;
    list-style: none;
  }

  .list li {
    padding: var(--space-2) var(--space-3);
    border: 1px solid var(--color-border);
    border-left: 3px solid var(--color-decision);
    border-radius: var(--radius-md);
    background: var(--color-bg);
  }

  .meta {
    display: flex;
    flex-wrap: wrap;
    gap: var(--space-3);
  }

  .muted {
    color: var(--color-text-muted);
  }

  .problem {
    padding: var(--space-2) var(--space-3);
    border: 1px solid var(--color-danger);
    border-radius: var(--radius-md);
    background: var(--color-danger-soft);
  }
</style>
