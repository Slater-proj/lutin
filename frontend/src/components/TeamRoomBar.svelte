<script lang="ts">
  // How the team fits in this machine: the model once, one conversation per agent, what stays free, and the sentence of the server that says why
  // there are not more agents. Asked again when the number of agents changes.
  import { api } from "../lib/api";
  import { language, t } from "../lib/messages";
  import { memoryText } from "../lib/placement";
  import { roomShares, type TeamRoom } from "../lib/team";
  import Icon from "./Icon.svelte";

  let { agents }: { agents: number } = $props();

  const lang = language();
  let room = $state<TeamRoom | null>(null);
  const shares = $derived(room ? roomShares(room) : null);

  $effect(() => {
    const asked = agents;
    let gone = false;
    api<TeamRoom>("GET", `/team-room?agents=${asked}`)
      .then((answer) => {
        if (!gone) room = answer;
      })
      .catch(() => {
        if (!gone) room = null; // the form works without the picture
      });
    return () => (gone = true);
  });
</script>

{#if room}
  <div class="room">
    {#if shares && room.alone}
      <div class="bar" role="img" aria-label={t("team.room_label", memoryText(room.alone.vram + room.alone.ram - room.one_more, lang), memoryText(room.one_more, lang))}>
        <i class="model" style:flex-grow={shares.model}></i>
        {#each shares.agents as share, index (index)}<i class="agent" style:flex-grow={share}></i>{/each}
        <i class="free" style:flex-grow={shares.free}></i>
      </div>
      <p class="words" aria-hidden="true">
        <span><i class="model"></i>{room.model} · {t("team.room_model")}</span>
        <span><i class="agent"></i>{t("team.room_agent")}</span>
        <span><i class="free"></i>{t("team.room_free")}</span>
      </p>
    {/if}
    <p class="why" class:fewer={room.agents < room.wanted} role="status"><Icon name={room.agents < room.wanted ? "info" : "check"} size={16} />{room.text}</p>
  </div>
{/if}

<style>
  .room {
    display: flex;
    flex-direction: column;
    gap: var(--space-2);
  }

  .bar {
    display: flex;
    gap: 2px;
    height: 1.25rem;
    overflow: hidden;
    border-radius: var(--radius-sm);
    background: var(--color-surface-raised);
  }

  .bar i {
    flex: 0 1 0;
    min-width: 0;
  }

  .bar .agent {
    min-width: 6px;
    animation: arrive var(--motion-slow) var(--ease-standard);
  }

  .model {
    background: var(--color-vram);
  }

  .agent {
    background: var(--color-agent);
  }

  .free {
    background: transparent;
  }

  @keyframes arrive {
    from {
      opacity: 0;
    }
  }

  .words {
    display: flex;
    flex-wrap: wrap;
    gap: var(--space-1) var(--space-4);
    margin: 0;
    color: var(--color-text-muted);
    font-size: var(--text-xs);
  }

  .words span {
    display: inline-flex;
    align-items: center;
    gap: var(--space-1);
  }

  .words i {
    width: 0.625rem;
    height: 0.625rem;
    border-radius: 3px;
  }

  .words .free {
    border: 1px solid var(--color-border-strong);
  }

  .why {
    display: flex;
    align-items: flex-start;
    gap: var(--space-2);
    margin: 0;
    color: var(--color-text-muted);
    font-size: var(--text-sm);
  }

  .why :global(.icon) {
    margin-top: 0.2em;
    color: var(--color-accent-text);
  }

  .why.fewer {
    padding: var(--space-2) var(--space-3);
    border-radius: var(--radius-sm);
    background: var(--color-waiting-soft);
    color: var(--color-text);
  }

  .why.fewer :global(.icon) {
    color: var(--color-waiting);
  }
</style>
