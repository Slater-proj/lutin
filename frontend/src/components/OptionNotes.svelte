<script lang="ts">
  // What changes how the next answer behaves, said in words over the field while it is on: work done without asking, a dry run, a plan first.
  import { t } from "../lib/messages";
  import { closeNote, isClosed } from "../lib/dock_notes.svelte";
  import CloseNote from "./CloseNote.svelte";
  import type { ConversationOptions } from "../lib/types";

  let { options, conversation }: { options: ConversationOptions; conversation: string } = $props();
  const automatic = $derived([options.auto_approve_writes ? t("opt.auto_writes_short") : "", options.auto_approve_commands ? t("opt.auto_commands_short") : ""].filter(Boolean));
  const said = $derived([...automatic, options.dry_run ? "dry" : "", options.plan_first ? "plan" : ""].join("/"));
</script>

{#if said.replaceAll("/", "") && !isClosed(conversation, "options", said)}
  <div class="option-notes">
    {#if automatic.length}<span class="auto" role="status">{t("opt.auto_on", automatic.join(", "))}</span>{/if}
    {#if options.dry_run}<span class="auto dry">{t("opt.dry_run_on")}</span>{/if}
    {#if options.plan_first}<span class="auto plan-first">{t("opt.plan_first_on")}</span>{/if}
    <CloseNote what={t("dock.options")} onclose={() => closeNote(conversation, "options", said)} />
  </div>
{/if}

<style>
  .option-notes {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: var(--space-2);
  }

  .auto {
    padding: 0.2rem var(--space-3);
    border-radius: var(--radius-pill);
    background: var(--color-warning-soft);
    font-size: var(--text-xs);
    font-weight: var(--weight-strong);
  }

  .dry,
  .plan-first {
    background: var(--color-accent-soft);
    color: var(--color-accent-text);
  }
</style>
