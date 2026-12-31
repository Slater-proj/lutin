<script lang="ts">
  // The one small celebration of the first answer (2.2 step 6.5): when the first conversation of this Lutin gets its first answer, a note
  // rises above the field of the message and a few sparks leave the logo once (transform and opacity, within 320 ms); then nothing moves.
  // It says it in words too (role="status"), goes by itself after a while or with its button, and never comes again in this browser.
  import { onMount } from "svelte";
  import { t } from "../lib/messages";
  import Icon from "./Icon.svelte";

  let { onclose }: { onclose: () => void } = $props();
  const SPARKS = 8;
  const SHOWN_MS = 9000;

  onMount(() => {
    const timer = setTimeout(onclose, SHOWN_MS);
    return () => clearTimeout(timer);
  });
</script>

<div class="first-answer" role="status">
  <span class="burst" aria-hidden="true">
    <img src="/logo.svg" alt="" width="28" height="28" />
    {#each Array.from({ length: SPARKS }, (_, index) => index) as index (index)}
      <span class="spark" style={`--turn: ${(index * 360) / SPARKS}deg`}></span>
    {/each}
  </span>
  <p><strong>{t("first.title")}</strong> {t("first.body")}</p>
  <button type="button" class="icon close" onclick={onclose}><Icon name="close" size={16} /><span class="visually-hidden">{t("first.close")}</span></button>
</div>

<style>
  .first-answer {
    display: flex;
    align-items: center;
    gap: var(--space-3);
    margin: 0 auto var(--space-2);
    max-inline-size: var(--chat-width);
    padding: var(--space-2) var(--space-3);
    border: 1px solid var(--color-accent);
    border-radius: var(--radius-lg);
    background: var(--color-accent-soft);
    color: var(--color-accent-text);
    box-shadow: var(--shadow-2);
    animation: first-rise var(--motion-slow) var(--ease-spring) both;
  }

  p {
    flex: 1;
    font-size: var(--text-sm);
  }

  .burst {
    position: relative;
    display: grid;
    place-items: center;
    flex: none;
    inline-size: 2.5rem;
    block-size: 2.5rem;
  }

  /* A spark leaves the logo along its own direction and fades, once. */
  .spark {
    position: absolute;
    inline-size: 0.3rem;
    block-size: 0.3rem;
    border-radius: var(--radius-pill);
    background: var(--color-accent);
    opacity: 0;
    transform: rotate(var(--turn)) translateY(0);
    animation: spark var(--motion-slow) var(--ease-standard) both;
  }

  @keyframes spark {
    from {
      opacity: 1;
      transform: rotate(var(--turn)) translateY(0);
    }
    to {
      opacity: 0;
      transform: rotate(var(--turn)) translateY(-1.4rem);
    }
  }

  @keyframes first-rise {
    from {
      opacity: 0;
      transform: translateY(var(--motion-rise));
    }
  }

  .close {
    display: inline-flex;
    align-items: center;
    justify-content: center;
    min-inline-size: var(--target);
    min-block-size: var(--target);
    border: 0;
    background: none;
    color: inherit;
    cursor: pointer;
  }
</style>
