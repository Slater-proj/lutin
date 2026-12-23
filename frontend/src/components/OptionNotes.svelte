<script lang="ts">
  // What changes how the next answer behaves, said in words over the field while it is on: work done without asking, a dry run, a plan first.
  import { t } from "../lib/messages";
  import type { ConversationOptions } from "../lib/types";

  let { options }: { options: ConversationOptions } = $props();
  const automatic = $derived([options.auto_approve_writes ? t("opt.auto_writes_short") : "", options.auto_approve_commands ? t("opt.auto_commands_short") : ""].filter(Boolean));
</script>

{#if automatic.length || options.dry_run || options.plan_first}
  <div class="option-notes">
    {#if automatic.length}<span class="auto" role="status">{t("opt.auto_on", automatic.join(", "))}</span>{/if}
    {#if options.dry_run}<span class="auto dry">{t("opt.dry_run_on")}</span>{/if}
    {#if options.plan_first}<span class="auto plan-first">{t("opt.plan_first_on")}</span>{/if}
  </div>
{/if}

<style>
  .option-notes {
    display: flex;
    flex-wrap: wrap;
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
