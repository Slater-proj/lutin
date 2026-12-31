<script lang="ts">
  // The model that answers, under the field: those of this machine by what they are for, those of each paired machine under its name, those of the online
  // providers (for this conversation only), and how long an answer may be. Choosing one closes the panel: arrow keys only move, they never load a model on their way.
  import Icon from "./Icon.svelte";
  import Pop from "./Pop.svelte";
  import { AUTOMATIC, choiceValue, type Selector } from "../lib/machines";
  import { byUse } from "../lib/model_card";
  import { language, t, type MessageKey } from "../lib/messages";
  import { dollars, onlineValue, type Budget, type OnlineChoice, type OnlineProvider } from "../lib/online";
  import { ownPlace, PLACES, type AnswerPlace, type PlaceView } from "../lib/answer_place";
  import type { ConversationOptions } from "../lib/types";

  let { choices, unread = false, automatic = false, localByUse, loaded = false, engineStopped = false, disabled = false, options, online = [], onlineNow = null, budget = null, place = null, onchoose, onplace, onchange }: {
    choices: Selector | null;
    /** The list of the models could not be read: nothing is known, which is not « none is installed ». */
    unread?: boolean;
    /** Lutin picks a model of this machine for each request (the setting `routing`); picking one by hand ends it. */
    automatic?: boolean;
    localByUse: { use: string; names: string[] }[];
    /** The model in use is in memory: the next answer starts at once. */
    loaded?: boolean;
    /** The engine of this machine does not run: its list of models is empty for that reason, not because none is installed. */
    engineStopped?: boolean;
    disabled?: boolean;
    options: ConversationOptions | null;
    online?: OnlineProvider[];
    /** The online model this conversation uses. */
    onlineNow?: OnlineChoice | null;
    budget?: Budget | null;
    /** Where this conversation is answered: chosen here for it, in Models › Online for all of them. */
    place?: PlaceView | null;
    onchoose: (value: string) => void;
    onplace: (patch: Partial<ConversationOptions>) => void;
    onchange: (patch: Partial<ConversationOptions>) => void;
  } = $props();

  const LENGTHS = [0, 512, 1024, 2048, 4096, 8192, 16384, 32768]; // the choices of the server (storage.LONGUEURS)
  let open = $state(false);

  const none = $derived(!onlineNow && (!choices || (choices.local.length === 0 && choices.groups.length === 0)));
  const ownModel = $derived(onlineNow ? "" : (options?.style?.model ?? "")); // the model of this conversation alone (StyleChoice)
  const current = $derived(onlineNow ? onlineValue(onlineNow.engine, onlineNow.model) : ownModel ? choiceValue("", ownModel) : (choices?.current ?? ""));
  const several = $derived((choices?.local.length ?? 0) > 1); // one model only: there is nothing to pick between
  const auto = $derived(automatic && several && !onlineNow && !ownModel && !!choices?.current.startsWith("|"));
  const locked = $derived(place?.everywhere === "local_only"); // « only this machine » for everything: no conversation goes around it
  const offeredOnline = $derived(place?.mode === "local_only" ? [] : online);
  const next = $derived(
    !place ? "" : onlineNow ? t("place.next_online", onlineNow.model, onlineNow.name)
      : place.first === "nowhere" ? t("place.nowhere") + " " + t(`place.why_${place.why}` as MessageKey)
        : place.mode === "prefer_online" && place.why ? t("place.instead") + " " + t(`place.why_${place.why}` as MessageKey)
          : t("place.next_here"),
  );
  const missing = $derived(!none && !onlineNow && !ownModel && choices?.missing ? choices.missing : null);
  const shown = $derived(
    onlineNow ? onlineNow.model : ownModel ? ownModel : !choices ? t(unread ? "chat.models_unread" : "diag.loading") : none ? t(engineStopped ? "chat.engine_off_model" : "chat.no_model")
      : missing ? (missing.off ? t("chat.machine_off", missing.model, missing.name) : t("chat.model_missing", missing.model))
        : auto ? t("chat.model_auto_short") : choices.current.slice(choices.current.indexOf("|") + 1),
  );
  const groups = $derived.by(() => {
    if (!choices) return [];
    const several = choices.groups.length > 0;
    const here = several
      ? [{ key: "here", name: t("chat.this_machine"), machine: "", models: localByUse.flatMap((group) => group.names) }]
      : localByUse.map((group) => ({ key: group.use, name: localByUse.length > 1 ? t(("card.use." + group.use) as MessageKey) : "", machine: "", models: group.names }));
    return [...here.filter((group) => group.models.length), ...choices.groups.map((group) => ({ key: "at-" + group.machine, name: group.name, machine: group.machine, models: byUse(group.models).flatMap((part) => part.names) }))];
  });

  function choose(value: string): void {
    open = false;
    if (value !== (auto ? AUTOMATIC : current)) onchoose(value);
  }

  function onkeydown(event: KeyboardEvent): void {
    if (event.key !== "ArrowDown" && event.key !== "ArrowUp") return;
    const all = [...(event.currentTarget as HTMLElement).querySelectorAll<HTMLElement>("button")];
    const at = all.indexOf(document.activeElement as HTMLElement);
    if (at < 0) return;
    event.preventDefault();
    all[(at + (event.key === "ArrowDown" ? 1 : all.length - 1)) % all.length].focus();
  }
</script>

<Pop kind="model" bind:open {disabled} name={t("chat.model_title")} label={t("chat.model_button", shown)} title={missing?.off ? t("chat.machine_off_help", missing.name) : t("chat.model_title")}>
  {#snippet trigger()}{#if onlineNow}<Icon name="cloud" size={16} />{:else}<span class="dot" class:loaded class:absent={none || !!missing} aria-hidden="true"></span>{/if}<span class="pick-text" data-model={current}>{shown}</span><Icon name="chevron" size={14} />{/snippet}
  {#if missing}<p class="pop-note missing">{missing.off ? t("chat.machine_off_help", missing.name) : t("chat.model_missing", missing.model)}</p>{/if}
  {#if place && options?.answer_place !== undefined}
    <label class="pop-field where">
      <span>{t("place.here_title")}<small>{next}</small></span>
      <select value={place.own ? place.mode : ""} disabled={locked} title={t(locked ? "place.locked" : (`place.${place.mode}_help` as MessageKey))} onchange={(event) => onplace({ answer_place: event.currentTarget.value as AnswerPlace | "" })}>
        <option value="">{t("place.as_everywhere", t(`place.${place.everywhere}` as MessageKey))}</option>
        {#each PLACES as mode (mode)}{#if ownPlace(mode, place)}<option value={mode}>{t(`place.${mode}` as MessageKey)}</option>{/if}{/each}
      </select>
    </label>
    <p class="pop-note about-place">{t(locked ? "place.locked" : (`place.${place.mode}_help` as MessageKey))}</p>
  {/if}
  {#if none}
    <p class="pop-note">{t(!choices ? (unread ? "chat.models_unread" : "diag.loading") : engineStopped ? "chat.engine_off_model" : "chat.no_model_notice")}</p>
  {/if}
  {#if !none || offeredOnline.length}
    <!-- svelte-ignore a11y_no_static_element_interactions (the arrow keys are added to the buttons inside, which work without them) -->
    <div class="models" {onkeydown}>
      {#if several}
        <section aria-label={t("chat.model_auto")}>
          <ul><li><button type="button" class="one auto" data-value={AUTOMATIC} aria-current={auto ? "true" : undefined} onclick={() => choose(AUTOMATIC)}>
            <span class="tick"><Icon name={auto ? "check" : "spark"} size={16} /></span><span>{t("chat.model_auto")}<small>{t("chat.model_auto_help")}</small></span>
          </button></li></ul>
        </section>
      {/if}
      {#each groups as group (group.key)}
        <section aria-label={group.name || t("chat.model_title")}>
          {#if group.name}<h3 class="pop-group">{group.name}</h3>{/if}
          <ul>
            {#each group.models as name (name)}
              {@const value = choiceValue(group.machine, name)}
              {@const chosen = value === current && !auto}
              <li><button type="button" class="one" data-value={value} aria-current={chosen ? "true" : undefined} onclick={() => choose(value)}>
                <span class="tick">{#if chosen}<Icon name="check" size={16} />{/if}</span><span>{name}</span>
              </button></li>
            {/each}
          </ul>
        </section>
      {/each}
      {#each offeredOnline as provider (provider.id)}
        <section class="online" aria-label={t("online.menu_group", provider.name)}>
          <h3 class="pop-group">{t("online.menu_group", provider.name)}</h3>
          <ul>
            {#each provider.chosen as name (name)}
              {@const value = onlineValue(provider.id, name)}
              {@const chosen = value === current}
              <li><button type="button" class="one" data-value={value} aria-current={chosen ? "true" : undefined} onclick={() => choose(value)}>
                <span class="tick">{#if chosen}<Icon name="check" size={16} />{:else}<Icon name="cloud" size={16} />{/if}</span><span>{name}</span>
              </button></li>
            {/each}
          </ul>
        </section>
      {/each}
    </div>
  {/if}
  {#if options}
    <label class="pop-field length">
      <span>{t("opt.length")}<small>{t("opt.length_help")}</small></span>
      <select value={options.num_predict} onchange={(event) => onchange({ num_predict: Number(event.currentTarget.value) })}>
        {#each LENGTHS as length (length)}<option value={length}>{length ? t("opt.length_tokens", length) : t("opt.length_free")}</option>{/each}
      </select>
    </label>
  {/if}
  <p class="pop-note">
    {#if onlineNow}{t(online.find((provider) => provider.id === onlineNow.engine)?.free ? "online.menu_note_free" : "online.menu_note", onlineNow.name)}{#if budget?.budget && !online.find((provider) => provider.id === onlineNow.engine)?.free}{" " + t("online.menu_budget", dollars(budget.spent, language()), dollars(budget.budget, language()))}{/if}{:else}{t(ownModel ? "chat.model_here_only" : "chat.model_everywhere")}{/if}
  </p>
  <nav class="pop-links" aria-label={t("chat.model")}><a href="#/models" onclick={() => (open = false)}>{t("chat.model_all")}</a><a href="#/models/online" onclick={() => (open = false)}>{t(place ? "place.for_all" : "online.menu_add")}</a></nav>
</Pop>

<style>
  .dot {
    flex: none;
    width: 0.6rem;
    height: 0.6rem;
    border-radius: 50%;
    box-shadow: inset 0 0 0 2px var(--color-text-muted); /* an empty ring: not in memory; the header says it in words */
  }

  .dot.loaded {
    background: var(--color-accent);
    box-shadow: none;
  }

  .dot.absent {
    background: var(--color-warning);
    box-shadow: none;
  }

  .models {
    display: flex;
    flex-direction: column;
    gap: var(--space-2);
  }

  ul {
    margin: 0;
    padding: 0;
    list-style: none;
  }

  .one {
    display: flex;
    align-items: center;
    gap: var(--space-2);
    width: 100%;
    min-height: var(--target);
    padding: var(--space-1) var(--space-2);
    border: 0;
    border-radius: var(--radius-md);
    background: transparent;
    color: var(--color-text);
    text-align: start;
    overflow-wrap: anywhere;
    cursor: pointer;
  }

  .one:hover {
    background: var(--color-surface-raised);
  }

  .one[aria-current="true"] {
    background: var(--color-accent-soft);
    font-weight: var(--weight-strong);
  }

  .one small {
    display: block;
    color: var(--color-text-muted);
    font-size: var(--text-xs);
    font-weight: 400;
  }

  .tick {
    display: inline-flex;
    flex: none;
    width: 1rem;
    color: var(--color-accent-text);
  }

  /* Its names are long: the list is under its title, as wide as the panel. */
  .where {
    flex-direction: column;
    align-items: stretch;
  }

  .where select {
    width: 100%;
    max-width: none;
  }

  .about-place {
    margin-top: 0;
  }

  .length {
    border-top: 1px solid var(--color-border);
    padding-top: var(--space-2);
  }
</style>
