<script lang="ts">
  // The plan being followed, over the field: one line (where Lutin is), its steps under it when asked. Lutin ticks them itself: nothing is waited from the
  // person, and the line says so. It leaves once every step is done; the whole plan (goal, criteria, changes) is in « This conversation ».
  import { closeNote, isClosed } from "../lib/dock_notes.svelte";
  import { t } from "../lib/messages";
  import { stepNow, type Structure } from "../lib/structured_plan";
  import CloseNote from "./CloseNote.svelte";
  import Icon from "./Icon.svelte";

  let { conversation, structure, running, onmore, ongoon }: {
    conversation: string;
    structure: Structure;
    /** An answer is being written: the plan moves by itself. */
    running: boolean;
    onmore: () => void;
    /** Asks Lutin to go on with the plan; absent when nothing can be sent. */
    ongoon?: (() => void) | undefined;
  } = $props();

  let open = $state(false);
  const now = $derived(stepNow(structure));
  const said = $derived(structure.steps.map((step) => step.text).join("\n"));
</script>

{#if now && !isClosed(conversation, "plan", said)}
  <section class="progress" aria-label={t("splan.title")}>
    <div class="line">
      <button type="button" class="fold" aria-expanded={open} onclick={() => (open = !open)}>
        <Icon name="list" size={16} />
        <span class="what"><strong>{running ? t("splan.step", now.at, now.of) : t("splan.paused", now.done, now.of)}</strong> <span class="step">{now.text}</span></span>
        <Icon name={open ? "chevron_up" : "chevron"} size={16} />
      </button>
      {#if !running && ongoon}<button type="button" class="button quiet go" onclick={ongoon}>{t("splan.go_on")}</button>{/if}
      <CloseNote what={t("splan.title")} onclose={() => closeNote(conversation, "plan", said)} />
    </div>
    <span class="bar" aria-hidden="true"><span style={`transform: scaleX(${now.of ? now.done / now.of : 0})`}></span></span>
    {#if open}
      <div class="more">
        <p class="muted">{t("splan.nothing_to_do")}</p>
        <ol>
          {#each structure.steps as step (step.index)}
            <li class={step.state} class:now={step.text === now.text && step.state !== "done"}>
              <span class="mark" aria-hidden="true">{#if step.state === "done"}<Icon name="check" size={14} />{/if}</span>
              <span>{step.text}<span class="visually-hidden"> : {t(`splan.state.${step.state}`)}</span></span>
            </li>
          {/each}
        </ol>
        <div><button type="button" class="link" onclick={onmore}>{t("splan.whole")}</button></div>
      </div>
    {/if}
  </section>
{/if}

<style>
  .progress {
    display: flex;
    flex: none;
    flex-direction: column;
    gap: var(--space-1);
    padding: var(--space-1) var(--space-2) var(--space-2);
    border: 1px solid var(--color-border);
    border-radius: var(--radius-md);
    background: var(--color-surface);
    font-size: var(--text-sm);
  }

  .line {
    display: flex;
    align-items: center;
    gap: var(--space-2);
  }

  .fold {
    display: flex;
    flex: 1;
    align-items: center;
    gap: var(--space-2);
    min-width: 0;
    min-height: 2rem;
    padding: 0 var(--space-1);
    border: 0;
    border-radius: var(--radius-sm);
    background: transparent;
    color: var(--color-text);
    font: inherit;
    text-align: left;
    cursor: pointer;
  }

  .fold:hover {
    background: var(--color-surface-raised);
  }

  .fold :global(svg) {
    flex: none;
    color: var(--color-text-muted);
  }

  .what {
    flex: 1;
    min-width: 0;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }

  .step {
    color: var(--color-text-muted);
  }

  .go {
    min-height: 2rem;
    padding: 0 var(--space-3);
    font-size: var(--text-sm);
  }

  .bar {
    height: 3px;
    margin: 0 var(--space-1);
    overflow: hidden;
    border-radius: var(--radius-pill);
    background: var(--color-surface-raised);
  }

  .bar span {
    display: block;
    height: 100%;
    background: var(--color-accent);
    transform-origin: left;
    transition: transform var(--motion-slow) var(--ease-standard);
  }

  .more {
    display: flex;
    flex-direction: column;
    gap: var(--space-2);
    max-height: 14rem;
    padding: var(--space-2) var(--space-1) 0;
    position: relative;
    overflow-y: auto;
  }

  .more p,
  .more ol {
    margin: 0;
  }

  ol {
    display: flex;
    flex-direction: column;
    gap: var(--space-1);
    padding: 0;
    list-style: none;
  }

  li {
    display: flex;
    gap: var(--space-2);
    overflow-wrap: anywhere;
  }

  .mark {
    display: inline-grid;
    flex: none;
    place-items: center;
    width: 1.1rem;
    height: 1.1rem;
    margin-top: 0.15rem;
    border: 1px solid var(--color-border-strong);
    border-radius: var(--radius-pill);
  }

  .done .mark {
    border-color: transparent;
    background: var(--color-accent-soft);
    color: var(--color-accent-text);
  }

  .done,
  .dropped {
    color: var(--color-text-muted);
  }

  .dropped {
    text-decoration: line-through;
  }

  .now {
    font-weight: var(--weight-strong);
  }

  .now .mark {
    border-color: var(--color-accent);
    box-shadow: inset 0 0 0 3px var(--color-surface), inset 0 0 0 1rem var(--color-accent);
  }

  .muted {
    color: var(--color-text-muted);
  }

  .link {
    min-height: 2rem;
    padding: 0;
    border: 0;
    background: transparent;
    color: var(--color-accent-text);
    font-weight: var(--weight-strong);
    text-decoration: underline;
    cursor: pointer;
  }

  @media (pointer: coarse) {
    .fold,
    .go,
    .link {
      min-height: var(--target);
    }
  }

  @media (max-width: 40rem) {
    .what {
      white-space: normal;
    }
  }
</style>
