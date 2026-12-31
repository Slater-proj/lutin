<script lang="ts">
  // What the model learned in this conversation waits for the person's validation (ADR 0024): nothing is kept before they accept it, and the
  // model's own card only says « memoriser ». This line tells how many notes wait and leads to where they are decided. Read again when `tick` moves.
  import { api } from "../lib/api";
  import { closeNote, isClosed } from "../lib/dock_notes.svelte";
  import { t } from "../lib/messages";
  import CloseNote from "./CloseNote.svelte";

  let { tick, conversation }: { tick: number; conversation: string } = $props();

  let waiting = $state(0);
  let sequence = 0;

  $effect(() => {
    void tick;
    const mine = ++sequence;
    void api<{ waiting: number }>("GET", "/proposals?kind=fact,preference,decision,lesson").then(
      (answer) => {
        if (mine === sequence) waiting = answer.waiting;
      },
      () => {
        if (mine === sequence) waiting = 0; // before the data update (409) or on a failure: nothing is said
      },
    );
  });
</script>

{#if waiting > 0 && !isClosed(conversation, "memory", String(waiting))}
  <p class="memory-waiting" role="status"><span>{t("memory.waiting", waiting)} <a href="#/memory/waiting">{t("memory.waiting_see")}</a></span><CloseNote what={t("dock.memory")} onclose={() => closeNote(conversation, "memory", String(waiting))} /></p>
{/if}

<style>
  .memory-waiting {
    display: flex;
    align-items: center;
    gap: var(--space-2);
    margin: 0;
    padding: var(--space-2) var(--space-3);
    border-radius: var(--radius-md);
    background: var(--color-surface-raised);
    font-size: var(--text-sm);
  }
</style>
