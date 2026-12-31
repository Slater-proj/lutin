<script lang="ts">
  // What may leave (#/journal/permissions): where the engine in use answers, then the two switches of every project, what belongs to none first. With
  // `only`, the switches of that project alone (its Permissions tab).
  import { onMount } from "svelte";
  import { api } from "../lib/api";
  import { t } from "../lib/messages";
  import { NO_PROJECT, type Policies, type Policy } from "../lib/outbound";
  import { may } from "../lib/rights.svelte";
  import { explainError } from "../lib/session_rights";
  import Box from "./Box.svelte";
  import OutboundPolicy from "./OutboundPolicy.svelte";
  import RightsNote from "./RightsNote.svelte";

  let { only = "" }: { only?: string } = $props();

  let view = $state<Policies | null>(null);
  let problem = $state("");
  const shown = $derived((view?.policies ?? []).filter((policy) => !only || policy.project === only));
  const away = $derived(view && view.engine.place !== "this_machine" && view.engine.place !== "paired_machine" ? view.engine : null);
  const allows = (policy: Policy): boolean => (away?.place === "internet" ? policy.internet : policy.local_network);

  onMount(() => {
    api<Policies>("GET", "/outbound/policies").then((answer) => (view = answer), (cause: unknown) => (problem = explainError(cause)));
  });

  function changed(policy: Policy): void {
    if (view) view = { ...view, policies: view.policies.map((entry) => (entry.project === policy.project ? policy : entry)) };
  }
</script>

{#if problem}<p class="problem" role="alert">{problem}</p>{/if}
{#if view}
  {#if only}
    <section class="alone" aria-labelledby="outbound-only-title">
      <h3 id="outbound-only-title">{t("journal.may_leave")}</h3>
      <p class="muted">{t("journal.may_leave_help")} <a href="#/journal/sends">{t("journal.see_log")}</a></p>
      {#each shown as policy (policy.project)}<OutboundPolicy {policy} canConfigure={may()} onchanged={changed} />{:else}<p class="muted">{t("journal.not_found_project")}</p>{/each}
    </section>
  {:else}
    <p class="engine" class:away>{away ? t("journal.engine_away", away.name, t(`journal.place.${away.place as "internet"}`), away.host) : t("journal.engine_here", view.engine.name)}</p>
    <RightsNote />
    <div class="cards">
      {#each shown as policy (policy.project)}
        <Box>
          <h2>{policy.project === NO_PROJECT ? t("journal.no_project") : policy.name}</h2>
          {#if policy.project === NO_PROJECT}<p class="muted">{t("journal.no_project_help")}</p>{/if}
          {#if away && !allows(policy)}<p class="muted">{t("journal.engine_refused")}</p>{/if}
          <OutboundPolicy {policy} canConfigure={may()} onchanged={changed} />
        </Box>
      {/each}
    </div>
  {/if}
{:else if !problem}
  <p class="muted" role="status">{t("journal.loading")}</p>
{/if}

<style>
  .cards {
    display: grid;
    grid-template-columns: repeat(auto-fill, minmax(min(100%, 22rem), 1fr));
    gap: var(--space-4);
    align-items: start;
  }

  .alone {
    display: flex;
    flex-direction: column;
    gap: var(--space-3);
    padding: var(--space-4);
    border: 1px solid var(--color-border);
    border-radius: var(--radius-lg);
    background: var(--color-surface);
  }

  h2,
  h3 {
    margin: 0;
    font-size: var(--text-md);
    overflow-wrap: anywhere;
  }

  p {
    margin: 0;
  }

  .muted {
    color: var(--color-text-muted);
    font-size: var(--text-sm);
  }

  .engine {
    padding: var(--space-3) var(--space-4);
    border-radius: var(--radius-md);
    background: var(--color-accent-soft);
  }

  .engine.away {
    background: var(--color-warning-soft);
  }

  .problem {
    padding: var(--space-2) var(--space-3);
    border: 1px solid var(--color-danger);
    border-radius: var(--radius-md);
    background: var(--color-danger-soft);
  }
</style>
