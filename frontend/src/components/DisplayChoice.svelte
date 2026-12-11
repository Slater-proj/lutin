<script lang="ts">
  // Settings > General > Display: the theme and the animations, kept in this browser (lib/theme.ts, lib/motion.ts). A choice applies at
  // once, with no reload; the theme is also the button of the rail, and both show the same choice. Each choice is a card with a small
  // picture (2.2 step 6.4): the theme's own colours, how far a thing travels; the theme spreads in a circle from the click
  // (lib/theme_sweep.ts), and a sample message enters again each time « Animations » changes.
  import { onMount } from "svelte";
  import { t, type MessageKey } from "../lib/messages";
  import { applyMotion, effectiveMotion, MOTIONS, readMotion, type Motion } from "../lib/motion";
  import { readTheme, type Theme } from "../lib/theme";
  import { sweepTheme } from "../lib/theme_sweep";

  const THEMES: readonly Theme[] = ["system", "light", "dark"];

  let theme = $state<Theme>(readTheme());
  let motion = $state<Motion>(readMotion());
  let systemReduces = $state(false);
  const effective = $derived(effectiveMotion(motion, systemReduces));

  function chooseTheme(next: Theme, event: Event): void {
    if (next === theme) return;
    theme = next;
    void sweepTheme(next, event);
  }

  function chooseMotion(next: Motion): void {
    motion = next;
    applyMotion(next);
  }

  onMount(() => {
    const onTheme = (event: Event): void => void (theme = (event as CustomEvent<Theme>).detail); // changed from the rail
    addEventListener("lutin-theme", onTheme);
    const reduce = window.matchMedia("(prefers-reduced-motion: reduce)");
    const onSystem = (): void => void (systemReduces = reduce.matches);
    onSystem();
    reduce.addEventListener("change", onSystem);
    return () => {
      removeEventListener("lutin-theme", onTheme);
      reduce.removeEventListener("change", onSystem);
    };
  });
</script>

<!-- A window drawn in a theme: the tokens themselves, declared again under that scheme (data-scheme, styles/tokens.css). -->
{#snippet miniature(scheme: "light" | "dark")}
  <span class="window" data-scheme={scheme} aria-hidden="true">
    <span class="bar"></span>
    <span class="side"></span>
    <span class="lines"><span></span><span></span><span class="accent"></span></span>
  </span>
{/snippet}

<fieldset class="choice" data-choice="theme">
  <legend>{t("display.theme")}</legend>
  {#each THEMES as option (option)}
    <label class="card" class:on={theme === option}>
      <span class="picture">
        {#if option === "system"}
          <span class="halves">{@render miniature("light")}{@render miniature("dark")}</span>
        {:else}
          {@render miniature(option)}
        {/if}
      </span>
      <span class="name">
        <input type="radio" name="display-theme" value={option} checked={theme === option} onchange={(event) => chooseTheme(option, event)} />
        <span>{t(("display.theme." + option) as MessageKey)}</span>
      </span>
    </label>
  {/each}
</fieldset>

<fieldset class="choice" data-choice="motion" aria-describedby="display-motion-help">
  <legend>{t("display.motion")}</legend>
  {#each MOTIONS as option (option)}
    <label class="card" class:on={motion === option}>
      <span class={"picture trail " + option} aria-hidden="true">
        {#if option === "system"}<span class="screen"></span>{:else}<span class="ghost far"></span><span class="ghost near"></span><span class="dot"></span>{/if}
      </span>
      <span class="name">
        <input type="radio" name="display-motion" value={option} checked={motion === option} onchange={() => chooseMotion(option)} />
        <span>{t(("display.motion." + option) as MessageKey)}</span>
      </span>
    </label>
  {/each}
  <!-- What the choice does, shown at once: a message enters again each time the choice changes, as it will in the chat. -->
  <div class="preview" aria-hidden="true">
    {#key motion}
      <span class="sample">{t("display.motion.sample")}</span>
    {/key}
  </div>
  <p class="help" id="display-motion-help">
    {t(("display.motion.help." + effective) as MessageKey)}{#if motion === "system"}{" " + t(systemReduces ? "display.motion.system_reduces" : "display.motion.system_full")}{/if}
  </p>
</fieldset>

<style>
  .choice {
    display: grid;
    grid-template-columns: repeat(auto-fill, minmax(9.5rem, 1fr));
    gap: var(--space-3);
    margin: 0 0 var(--space-5);
    padding: 0;
    border: 0;
  }

  legend {
    margin-bottom: var(--space-2);
    padding: 0;
    color: var(--color-text-muted);
    font-size: var(--text-sm);
  }

  .card {
    display: flex;
    flex-direction: column;
    gap: var(--space-2);
    padding: var(--space-2);
    border: 1px solid var(--color-border);
    border-radius: var(--radius-lg);
    background: var(--color-surface);
    cursor: pointer;
    transition:
      background-color var(--motion-fast) var(--ease-standard),
      border-color var(--motion-fast) var(--ease-standard);
  }

  .card:hover {
    border-color: var(--color-border-strong);
  }

  .card.on {
    border-color: var(--color-accent);
    background: var(--color-accent-soft);
    color: var(--color-accent-text);
    font-weight: var(--weight-strong);
  }

  .card:has(input:focus-visible) {
    outline: 2px solid var(--color-focus);
    outline-offset: 2px;
  }

  .name {
    display: flex;
    align-items: center;
    gap: var(--space-2);
    min-height: var(--space-6);
    padding: 0 var(--space-1);
  }

  input {
    margin: 0;
    accent-color: var(--color-accent);
  }

  input:focus-visible {
    outline: none; /* the card shows the focus */
  }

  .picture {
    position: relative;
    display: block;
    block-size: 4.5rem;
    border-radius: var(--radius-md);
    overflow: hidden;
    background: var(--color-surface-raised);
  }

  /* A small window in a theme. */
  .halves {
    display: grid;
    grid-template-columns: 1fr 1fr;
    block-size: 100%;
  }

  .window {
    position: relative;
    display: block;
    block-size: 100%;
    background: var(--color-bg);
    border: 1px solid var(--color-border);
    border-radius: var(--radius-md);
  }

  .halves .window:first-child {
    border-start-end-radius: 0;
    border-end-end-radius: 0;
    border-inline-end: 0;
  }

  .halves .window:last-child {
    border-start-start-radius: 0;
    border-end-start-radius: 0;
    border-inline-start: 0;
  }

  .bar {
    position: absolute;
    inset: 0 0 auto;
    block-size: 0.75rem;
    background: var(--color-surface);
    border-block-end: 1px solid var(--color-border);
  }

  .side {
    position: absolute;
    inset: 0.75rem auto 0 0;
    inline-size: 28%;
    background: var(--color-surface-raised);
  }

  .lines {
    position: absolute;
    inset: 1.25rem var(--space-2) auto 36%;
    display: grid;
    gap: var(--space-1);
  }

  .lines span {
    display: block;
    block-size: 0.3rem;
    border-radius: var(--radius-pill);
    background: var(--color-border-strong);
  }

  .lines span:nth-child(2) {
    inline-size: 70%;
  }

  .lines .accent {
    inline-size: 45%;
    background: var(--color-accent);
  }

  /* How far a thing travels: a dot and its trail, shorter as there is less motion. */
  .trail {
    display: flex;
    align-items: center;
    justify-content: center;
    gap: var(--space-1);
  }

  .dot,
  .ghost {
    display: block;
    inline-size: 0.9rem;
    block-size: 0.9rem;
    border-radius: var(--radius-pill);
    background: var(--color-accent);
  }

  .ghost.far {
    opacity: 0.2;
  }

  .ghost.near {
    opacity: 0.5;
  }

  .trail.reduced .ghost.far,
  .trail.none .ghost {
    display: none;
  }

  .trail.reduced .ghost.near {
    opacity: 0.3;
  }

  .screen {
    display: block;
    inline-size: 2.75rem;
    block-size: 1.9rem;
    border: 2px solid var(--color-border-strong);
    border-block-end-width: 5px;
    border-radius: var(--radius-sm);
  }

  .preview {
    grid-column: 1 / -1;
    display: flex;
    min-block-size: 3.25rem;
    align-items: center;
    padding: var(--space-2) var(--space-3);
    border: 1px dashed var(--color-border);
    border-radius: var(--radius-lg);
  }

  .sample {
    padding: var(--space-2) var(--space-3);
    border-radius: var(--radius-lg) var(--radius-lg) var(--radius-sm) var(--radius-lg);
    background: var(--color-accent-soft);
    color: var(--color-accent-text);
    font-size: var(--text-sm);
    animation: sample-in var(--motion-slow) var(--ease-spring) both;
  }

  @keyframes sample-in {
    from {
      opacity: 0;
      transform: translateY(var(--motion-rise));
    }
  }

  .help {
    grid-column: 1 / -1;
    margin: 0;
    color: var(--color-text-muted);
    font-size: var(--text-sm);
  }
</style>
