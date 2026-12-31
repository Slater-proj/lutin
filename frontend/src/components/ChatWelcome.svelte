<script lang="ts">
  // What an empty conversation shows: the face, a few words, and starting points that fit where the person is: in a folder of code, this folder and its code;
  // elsewhere something to write or to create. One of them switches the deep research on, when the conversation can hold one.
  import Icon, { type IconName } from "./Icon.svelte";
  import LutinFace from "./LutinFace.svelte";
  import { t, type MessageKey } from "../lib/messages";

  let { onpick, online = false, code = false, onresearch }: {
    onpick: (text: string) => void;
    /** An online model answers: the page does not say that all runs here. */
    online?: boolean;
    /** The conversation works in a folder of code. */
    code?: boolean;
    /** Makes the next message a deep research (absent: this conversation cannot have one). */
    onresearch?: () => void;
  } = $props();

  type Idea = { icon: IconName; label: MessageKey; text?: MessageKey };
  const HERE: readonly Idea[] = [{ icon: "map", label: "chat.suggest_explain" }, { icon: "code", label: "chat.suggest_fix" }];
  const ANYWHERE: readonly Idea[] = [{ icon: "write", label: "chat.suggest_write" }, { icon: "spark", label: "chat.suggest_create_label", text: "chat.suggest_create" }];
  const ideas = $derived<Idea[]>([...(code ? HERE : ANYWHERE), { icon: "file", label: "chat.suggest_summarise" }, ...(onresearch ? [] : [code ? ANYWHERE[0] : HERE[0]])]);
</script>

<div class="welcome">
  <LutinFace mood="idle" size={64} />
  <h2>{t("chat.welcome")}</h2>
  <p>{t(online ? "chat.welcome_hint_online" : "chat.welcome_hint")}</p>
  <ul class="suggestions" aria-label={t("chat.suggestions")}>
    {#each ideas as idea (idea.label)}
      <li><button type="button" class="chip" onclick={() => onpick(t(idea.text ?? idea.label))}><Icon name={idea.icon} size={18} /><span>{t(idea.label)}</span></button></li>
    {/each}
    {#if onresearch}<li><button type="button" class="chip deep" onclick={onresearch}><Icon name="research" size={18} /><span>{t("chat.suggest_research")}</span></button></li>{/if}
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

  .suggestions li {
    animation: idea-in var(--motion-slow) var(--ease-standard) both;
  }

  .suggestions li:nth-child(2) {
    animation-delay: calc(var(--motion-stagger) / 3);
  }

  .suggestions li:nth-child(3) {
    animation-delay: calc(2 * var(--motion-stagger) / 3);
  }

  .suggestions li:nth-child(4) {
    animation-delay: var(--motion-stagger);
  }

  @keyframes idea-in {
    from {
      opacity: 0;
      transform: translateY(var(--motion-rise));
    }
  }

  .chip {
    display: flex;
    align-items: center;
    gap: var(--space-3);
    width: 100%;
    height: 100%; /* two ideas side by side are of one size */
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

  .chip :global(.icon) {
    flex: none;
    color: var(--color-accent-text);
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
