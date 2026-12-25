<script lang="ts">
  // What an empty conversation shows: the face, a few words, and starting points that fill the field.
  import LutinFace from "./LutinFace.svelte";
  import { t } from "../lib/messages";

  let { onpick, online = false }: { onpick: (text: string) => void; /** An online model answers: the page does not say that all runs here. */ online?: boolean } = $props();

  const SUGGESTIONS = ["chat.suggest_explain", "chat.suggest_write", "chat.suggest_fix", "chat.suggest_summarise"] as const;
</script>

<div class="welcome">
  <LutinFace mood="idle" size={64} />
  <h2>{t("chat.welcome")}</h2>
  <p>{t(online ? "chat.welcome_hint_online" : "chat.welcome_hint")}</p>
  <ul class="suggestions" aria-label={t("chat.suggestions")}>
    {#each SUGGESTIONS as key (key)}
      <li><button type="button" class="chip" onclick={() => onpick(t(key))}>{t(key)}</button></li>
    {/each}
  </ul>
</div>

<style>
  .welcome {
    display: flex;
    flex-direction: column;
    align-items: center;
    justify-content: center;
    gap: var(--space-3);
    max-width: 38rem;
    flex: 1 0 auto;
    margin: 0 auto;
    padding: var(--space-6) var(--space-4);
    text-align: center;
    color: var(--color-text-muted);
  }

  .welcome h2 {
    margin: 0;
    font-size: var(--text-xl);
    font-weight: 700;
    letter-spacing: -0.02em;
    line-height: 1.2;
    color: var(--color-text);
  }

  .suggestions {
    display: grid;
    grid-template-columns: repeat(2, minmax(0, 1fr));
    gap: var(--space-2);
    width: 100%;
    margin: var(--space-4) 0 0;
    padding: 0;
    list-style: none;
  }

  .chip {
    width: 100%;
    min-height: 3.5rem;
    padding: var(--space-3) var(--space-4);
    border: 1px solid var(--color-border);
    border-radius: var(--radius-lg);
    background: var(--color-surface);
    color: var(--color-text);
    font-size: var(--text-sm);
    text-align: left;
    cursor: pointer;
  }

  .chip:hover {
    border-color: var(--color-accent);
    background: var(--color-accent-soft);
  }

  @media (max-width: 520px) {
    .suggestions {
      grid-template-columns: minmax(0, 1fr);
    }

    .welcome h2 {
      font-size: 1.4rem;
    }
  }
</style>
