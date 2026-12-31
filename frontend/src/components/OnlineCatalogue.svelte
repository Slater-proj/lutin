<script lang="ts">
  // The models of one provider: searched, ticked for the menus, with what each can do and costs. A model without a price gets one here: nothing is sent
  // to it before.
  import { api } from "../lib/api";
  import { held } from "../lib/held";
  import { colon, known, language, t } from "../lib/messages";
  import { amount, dollars, searched, shortTokens, type OnlineModel, type OnlineProvider, type Price } from "../lib/online";
  import { explainError } from "../lib/session_rights";

  let { provider, canConfigure, onchanged }: { provider: OnlineProvider; canConfigure: boolean; onchanged: (provider: OnlineProvider) => void } = $props();

  const PAGE = 30;
  const lang = language();
  let models = $state<OnlineModel[] | null>(null);
  let problem = $state("");
  let query = $state("");
  let drawn = $state(PAGE);
  let busy = $state(false);
  let first = $state<ReadonlySet<string>>(new Set()); // those chosen when the list opened: ticking one does not move it under the pointer
  let pricing = $state(""); // the model whose price is being given
  let input = $state("");
  let output = $state("");
  let priceProblem = $state("");
  const found = $derived(searched(models ?? [], query, first));

  $effect(() => {
    const id = provider.id;
    api<{ models: OnlineModel[]; error: string }>("GET", `/online/providers/${id}/models`).then(
      (answer) => {
        models = answer.models;
        first = new Set(answer.models.filter((model) => model.chosen).map((model) => model.id));
        problem = answer.error;
      },
      (cause: unknown) => (problem = explainError(cause)),
    );
  });

  async function choose(model: OnlineModel, wanted: boolean): Promise<void> {
    if (!models) return;
    const before = models;
    models = models.map((entry) => (entry.id === model.id ? { ...entry, chosen: wanted } : entry));
    busy = true;
    problem = "";
    try {
      onchanged(await api<OnlineProvider>("PUT", `/online/providers/${provider.id}/models`, { chosen: models.filter((entry) => entry.chosen).map((entry) => entry.id) }));
    } catch (cause) {
      models = before;
      problem = explainError(cause);
    }
    busy = false;
  }

  function openPrice(model: OnlineModel): void {
    pricing = pricing === model.id ? "" : model.id;
    input = model.price ? String(model.price.input) : "";
    output = model.price ? String(model.price.output) : "";
    priceProblem = "";
  }

  async function savePrice(event: Event, model: OnlineModel, listed = false): Promise<void> {
    event.preventDefault();
    const wanted = listed ? { input: null, output: null } : { input: amount(input, true), output: amount(output, true) };
    if (!listed && (wanted.input === null || wanted.output === null)) return void (priceProblem = t("online.price_wrong"));
    busy = true;
    try {
      const { price } = await api<{ price: Price | null }>("PUT", "/online/prices", { engine: provider.id, model: model.id, ...wanted });
      models = (models ?? []).map((entry) => (entry.id === model.id ? { ...entry, price } : entry));
      pricing = "";
    } catch (cause) {
      priceProblem = explainError(cause);
    }
    busy = false;
  }

  const can = (model: OnlineModel): string => (model.capabilities ?? []).map((name) => known("online.can." + name)).filter(Boolean).join(" · ");
</script>

<section class="catalogue" aria-label={t("online.models_of", provider.name)}>
  {#if problem}<p class="problem" role="alert">{problem}</p>{/if}
  {#if !models}
    {#if !problem}<p class="muted" role="status">{t("online.models_loading")}</p>{/if}
  {:else}
    <div class="bar">
      <input type="search" bind:value={query} oninput={() => (drawn = PAGE)} placeholder={t("online.search")} aria-label={t("online.search")} />
      <p class="muted" role="status">{t("online.count", found.length, models.length)}</p>
    </div>
    <p class="muted">{t("online.price_unit")}</p>
    {#if !found.length}<p class="empty">{t("online.search_none")}</p>{/if}
    <ul>
      {#each found.slice(0, drawn) as model (model.id)}
        {@const field = `online-${provider.id}-${model.id}`}
        <li data-model={model.id}>
          <div class="line">
            <input id={field} type="checkbox" role="switch" checked={model.chosen} use:held={{ value: model.chosen, busy }} disabled={!canConfigure || busy} aria-label={t("online.in_menu", model.name)} onchange={(event) => choose(model, event.currentTarget.checked)} />
            <div class="about">
              <label for={field}>{model.name}</label>
              {#if model.name !== model.id}<code>{model.id}</code>{/if}
              <p class="muted">{[can(model), model.context ? t("online.context", shortTokens(model.context)) : ""].filter(Boolean).join(" · ")}</p>
            </div>
            <div class="price">
              {#if model.price}
                <span>{t("online.price", dollars(model.price.input, lang), dollars(model.price.output, lang))}</span>
                {#if model.price.source === "person"}<span class="muted">{t("online.price_typed")}</span>{/if}
              {:else}
                <span class="unknown">{t("online.price_unknown")}</span>
              {/if}
              {#if canConfigure}<button type="button" class="link" aria-expanded={pricing === model.id} onclick={() => openPrice(model)}>{t(model.price ? "online.price_change" : "online.price_set")}<span class="visually-hidden">{colon("", model.name)}</span></button>{/if}
            </div>
          </div>
          {#if pricing === model.id}
            <form class="priced" onsubmit={(event) => savePrice(event, model)}>
              {#if !model.price}<p>{t("online.price_unknown_help")}</p>{/if}
              <label>{t("online.price_input")}<input type="text" inputmode="decimal" autocomplete="off" bind:value={input} /></label>
              <label>{t("online.price_output")}<input type="text" inputmode="decimal" autocomplete="off" bind:value={output} /></label>
              <button type="submit" class="button primary" disabled={busy}>{t("online.save")}</button>
              {#if model.price?.source === "person"}<button type="button" class="button" disabled={busy} onclick={(event) => savePrice(event, model, true)}>{t("online.price_back")}</button>{/if}
              {#if priceProblem}<p class="problem" role="alert">{priceProblem}</p>{/if}
            </form>
          {/if}
        </li>
      {/each}
    </ul>
    {#if found.length > drawn}<button type="button" class="button quiet" onclick={() => (drawn += PAGE)}>{t("online.more", found.length - drawn)}</button>{/if}
  {/if}
</section>

<style>
  .catalogue {
    display: flex;
    flex-direction: column;
    gap: var(--space-3);
    padding-top: var(--space-3);
    border-top: 1px solid var(--color-border);
  }

  p {
    margin: 0;
  }

  .bar {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: var(--space-3);
  }

  .bar input {
    flex: 1 1 14rem;
    min-width: 0;
    min-height: var(--target);
  }

  ul {
    margin: 0;
    padding: 0;
    list-style: none;
  }

  li {
    padding: var(--space-3) 0;
    border-bottom: 1px solid var(--color-border);
  }

  .line {
    display: flex;
    flex-wrap: wrap;
    align-items: flex-start;
    gap: var(--space-2) var(--space-3);
  }

  .about {
    flex: 1 1 14rem;
    min-width: 0;
    overflow-wrap: anywhere;
  }

  .about label {
    display: block;
    font-weight: var(--weight-strong);
  }

  .about code {
    color: var(--color-text-muted);
    font-size: var(--text-xs);
  }

  .price {
    display: flex;
    flex-direction: column;
    align-items: flex-end;
    font-size: var(--text-sm);
    font-variant-numeric: tabular-nums;
    text-align: end;
  }

  .unknown {
    padding: 0 var(--space-2);
    border-radius: var(--radius-pill);
    background: var(--color-warning-soft);
  }

  .link {
    min-height: 1.75rem;
    padding: 0;
    border: 0;
    background: none;
    color: var(--color-accent-text);
    text-decoration: underline;
    cursor: pointer;
  }

  .priced {
    display: flex;
    flex-wrap: wrap;
    align-items: flex-end;
    gap: var(--space-2) var(--space-3);
    margin-top: var(--space-3);
    padding: var(--space-3);
    border-radius: var(--radius-md);
    background: var(--color-surface-raised);
    font-size: var(--text-sm);
  }

  .priced p {
    flex-basis: 100%;
  }

  .priced label {
    display: flex;
    flex-direction: column;
    gap: var(--space-1);
  }

  .priced input {
    width: 10rem;
    min-height: var(--target);
  }

  .muted {
    color: var(--color-text-muted);
    font-size: var(--text-sm);
  }

  .problem {
    color: var(--color-danger);
  }

  @media (max-width: 720px) {
    .price {
      flex-basis: 100%;
      align-items: flex-start;
      text-align: start;
    }
  }
</style>
