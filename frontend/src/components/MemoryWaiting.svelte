<script lang="ts">
  // What the model learned in this conversation waits for the person's validation (ADR 0024): nothing is kept before they accept it, and the
  // model's own card only says « memoriser ». This line tells how many notes wait and leads to where they are decided. Read again when `tick` moves.
  import { api } from "../lib/api";
  import { t } from "../lib/messages";

  let { tick }: { tick: number } = $props();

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

{#if waiting > 0}
  <p class="memory-waiting" role="status">{t("memory.waiting", waiting)} <a href="#/settings/knowledge">{t("memory.waiting_see")}</a></p>
{/if}

<style>
  .memory-waiting {
    margin: 0;
    padding: var(--space-2) var(--space-3);
    border-radius: var(--radius-md);
    background: var(--color-surface-raised);
    font-size: var(--text-sm);
  }
</style>
