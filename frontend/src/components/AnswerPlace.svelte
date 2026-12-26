<script lang="ts">
  // Where answers come from, for every conversation: only this machine, this machine first, an online model first, only online (ADR 0049). Lutin does what is
  // chosen here and says it; the project, the card and the budget still decide what leaves.
  import { onMount } from "svelte";
  import { api } from "../lib/api";
  import { PLACES, type AnswerPlace } from "../lib/answer_place";
  import { t, type MessageKey } from "../lib/messages";
  import { offered, onlineValue, type OnlineView } from "../lib/online";
  import { NO_PROJECT, type Policies } from "../lib/outbound";
  import { may } from "../lib/rights.svelte";
  import { explainError } from "../lib/session_rights";
  import { settingsPath } from "../lib/settings";
  import Icon, { type IconName } from "./Icon.svelte";

  let { view }: { view: OnlineView } = $props();

  const ICONS: Record<AnswerPlace, IconName> = { local_only: "shield", prefer_local: "models", prefer_online: "cloud", online_only: "web" };
  let place = $state<AnswerPlace | null>(null);
  let model = $state(""); // "engine|model", "" for the one Lutin takes
  let closed = $state(false); // what belongs to no project keeps everything here
  let problem = $state("");
  const providers = $derived(offered(view));
  const far = $derived(place === "prefer_online" || place === "online_only");

  onMount(() => {
    api<{ answer_place: AnswerPlace; online_model: string }>("GET", "/settings").then((settings) => ((place = settings.answer_place), (model = settings.online_model)), (cause: unknown) => (problem = explainError(cause)));
    api<Policies>("GET", "/outbound/policies").then(({ policies }) => (closed = !policies.find((entry) => entry.project === NO_PROJECT)?.internet), () => undefined);
  });

  async function change(patch: { answer_place?: AnswerPlace; online_model?: string }): Promise<void> {
    const before = { place, model };
    if (patch.answer_place) place = patch.answer_place;
    if (patch.online_model !== undefined) model = patch.online_model;
    problem = "";
    try {
      // one field at a time: the place asks the right to configure Lutin, the model does not
      await api("PATCH", settingsPath(patch.answer_place ? "answer_place" : "online_model"), patch);
      dispatchEvent(new Event("lutin-models-changed")); // an open conversation reads it again
    } catch (cause) {
      place = before.place;
      model = before.model;
      problem = explainError(cause);
    }
  }
</script>

{#if place}
  <fieldset class="place" disabled={!may()}>
    <legend>{t("place.title")}</legend>
    <p class="muted">{t("place.help")}</p>
    <div class="choices">
      {#each PLACES as value (value)}
        <label class="choice" class:chosen={place === value}>
          <input type="radio" name="answer-place" {value} checked={place === value} onchange={() => change({ answer_place: value })} />
          <Icon name={ICONS[value]} size={20} />
          <span><strong>{t(`place.${value}` as MessageKey)}</strong><small>{t(`place.${value}_help` as MessageKey)}</small></span>
        </label>
      {/each}
    </div>
    {#if far && providers.length}
      <label class="model">{t("place.model")}
        <select value={model} onchange={(event) => change({ online_model: event.currentTarget.value })}>
          <option value="">{t("place.model_any")}</option>
          {#each providers as provider (provider.id)}
            <optgroup label={provider.name}>
              {#each provider.chosen as name (name)}<option value={onlineValue(provider.id, name).slice("online:".length)}>{name}</option>{/each}
            </optgroup>
          {/each}
        </select>
      </label>
    {/if}
    {#if far && !providers.length}<p class="note" role="status">{t("place.need_key")}</p>{/if}
    {#if far && closed}<p class="note" role="status">{t("place.closed")} <a href="#/journal/permissions">{t("place.see_permissions")}</a></p>{/if}
  </fieldset>
{/if}
{#if problem}<p class="problem" role="alert">{problem}</p>{/if}

<style>
  .place {
    display: flex;
    flex-direction: column;
    gap: var(--space-3);
    min-width: 0;
    margin: 0;
    padding: 0;
    border: 0;
  }

  legend {
    padding: 0;
    font-size: var(--text-md);
    font-weight: 600;
  }

  p {
    margin: 0;
  }

  .muted {
    color: var(--color-text-muted);
    font-size: var(--text-sm);
  }

  .choices {
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(min(100%, 21rem), 1fr));
    gap: var(--space-3);
  }

  .choice {
    position: relative;
    display: flex;
    align-items: flex-start;
    gap: var(--space-3);
    min-height: var(--target);
    padding: var(--space-3);
    border: 1px solid var(--color-border-strong);
    border-radius: var(--radius-lg);
    cursor: pointer;
    transition:
      border-color var(--motion-fast) var(--ease-standard),
      background-color var(--motion-fast) var(--ease-standard);
  }

  .choice:hover {
    background: var(--color-surface-raised);
  }

  .choice.chosen {
    border-color: var(--color-accent);
    background: var(--color-accent-soft);
  }

  .choice:focus-within {
    outline: 2px solid var(--color-accent);
    outline-offset: 2px;
  }

  .choice input {
    margin: 0.2rem 0 0;
    accent-color: var(--color-accent);
  }

  .choice input:focus-visible {
    outline: none; /* the whole card shows it */
  }

  .choice :global(svg) {
    flex: none;
    color: var(--color-accent-text);
  }

  .choice small {
    display: block;
    color: var(--color-text-muted);
    font-size: var(--text-sm);
  }

  .model {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: var(--space-2);
  }

  .model select {
    max-width: 100%;
  }

  .note {
    padding: var(--space-2) var(--space-3);
    border-radius: var(--radius-md);
    background: var(--color-warning-soft);
  }

  .problem {
    color: var(--color-danger-text, var(--color-danger));
  }
</style>
