<script lang="ts">
  // Settings > General > Display: the theme and the animations, kept in this browser (lib/theme.ts, lib/motion.ts). A choice applies at
  // once, with no reload; the theme is also the button of the rail, and both show the same choice.
  import { onMount } from "svelte";
  import { t, type MessageKey } from "../lib/messages";
  import { applyMotion, effectiveMotion, MOTIONS, readMotion, type Motion } from "../lib/motion";
  import { applyTheme, readTheme, type Theme } from "../lib/theme";

  const THEMES: readonly Theme[] = ["system", "light", "dark"];

  let theme = $state<Theme>(readTheme());
  let motion = $state<Motion>(readMotion());
  let systemReduces = $state(false);
  const effective = $derived(effectiveMotion(motion, systemReduces));

  function chooseTheme(next: Theme): void {
    theme = next;
    applyTheme(next);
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

<fieldset class="choice" data-choice="theme">
  <legend>{t("display.theme")}</legend>
  {#each THEMES as option (option)}
    <label class:on={theme === option}>
      <input type="radio" name="display-theme" value={option} checked={theme === option} onchange={() => chooseTheme(option)} />
      <span>{t(("display.theme." + option) as MessageKey)}</span>
    </label>
  {/each}
</fieldset>

<fieldset class="choice" data-choice="motion" aria-describedby="display-motion-help">
  <legend>{t("display.motion")}</legend>
  {#each MOTIONS as option (option)}
    <label class:on={motion === option}>
      <input type="radio" name="display-motion" value={option} checked={motion === option} onchange={() => chooseMotion(option)} />
      <span>{t(("display.motion." + option) as MessageKey)}</span>
    </label>
  {/each}
  <p class="help" id="display-motion-help">
    {t(("display.motion.help." + effective) as MessageKey)}{#if motion === "system"}{" " + t(systemReduces ? "display.motion.system_reduces" : "display.motion.system_full")}{/if}
  </p>
</fieldset>

<style>
  .choice {
    display: flex;
    flex-wrap: wrap;
    gap: var(--space-2);
    margin: 0 0 var(--space-4);
    padding: 0;
    border: 0;
  }

  legend {
    margin-bottom: var(--space-2);
    padding: 0;
    color: var(--color-text-muted);
    font-size: var(--text-sm);
  }

  label {
    display: inline-flex;
    align-items: center;
    gap: var(--space-2);
    min-height: var(--target);
    padding: 0 var(--space-4);
    border: 1px solid var(--color-border-strong);
    border-radius: var(--radius-pill);
    background: var(--color-surface);
    cursor: pointer;
    transition:
      background-color var(--motion-fast) var(--ease-standard),
      border-color var(--motion-fast) var(--ease-standard);
  }

  label.on {
    border-color: var(--color-accent);
    background: var(--color-accent-soft);
    color: var(--color-accent-text);
    font-weight: var(--weight-strong);
  }

  input {
    accent-color: var(--color-accent);
  }

  .help {
    flex: 1 1 100%;
    margin: var(--space-1) 0 0;
    color: var(--color-text-muted);
    font-size: var(--text-sm);
  }
</style>
