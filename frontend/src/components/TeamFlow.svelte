<script lang="ts">
  // Where the team is, from left to right: the planner, the agents (those of a same step one above the other: they may work together), the checks of
  // the project, the person. The words say it; the colour and the moving line only help.
  import { t } from "../lib/messages";
  import { phaseStage, steps, workerStage, type Stage, type TeamRun } from "../lib/team";
  import Icon, { type IconName } from "./Icon.svelte";

  let { run }: { run: TeamRun } = $props();

  const columns = $derived(steps(run.workers.filter((worker) => !worker.helps)));
  const MARKS: Record<Stage, IconName> = { done: "check", on: "spark", next: "waiting", stuck: "info" };
</script>

{#snippet stage(at: Stage, title: string, does: string, icon: IconName)}
  <div class={"stage " + at}>
    <span class="face"><Icon name={at === "done" ? MARKS.done : icon} size={16} /></span>
    <span class="said"><b>{title}</b><small>{does}</small></span>
  </div>
{/snippet}

<ol class="flow" aria-label={t("team.flow")}>
  <li>{@render stage(phaseStage(run, "plan"), t("team.flow_plan"), t("team.flow_plan_does"), "list")}</li>
  {#each columns as column, index (index)}
    <li class="column" class:live={column.some((worker) => workerStage(worker) === "on")}>
      {#each column as worker (worker.id)}
        {@render stage(workerStage(worker), worker.title, worker.profile_name || t("team.agent_copy"), "agents")}
      {/each}
    </li>
  {/each}
  <li class:live={phaseStage(run, "checks") === "on"}>{@render stage(phaseStage(run, "checks"), t("team.flow_checks"), t("team.flow_checks_does"), "shield")}</li>
  <li class:live={phaseStage(run, "you") === "on"}>{@render stage(phaseStage(run, "you"), t("team.flow_you"), t("team.flow_you_does"), "person")}</li>
</ol>

<style>
  .flow {
    display: flex;
    align-items: stretch;
    margin: 0;
    padding: var(--space-2) 0;
    overflow-x: auto;
    list-style: none;
  }

  li {
    position: relative;
    display: flex;
    flex: 1 1 8rem;
    flex-direction: column;
    justify-content: center;
    gap: var(--space-2);
    min-width: 8.5rem;
  }

  li + li {
    padding-left: var(--space-5);
  }

  /* the line that joins a step to the one before it; a light runs along it while the step is at work */
  li + li::before,
  li + li.live::after {
    position: absolute;
    top: 50%;
    left: 0;
    width: var(--space-5);
    height: 2px;
    background: var(--color-border-strong);
    content: "";
  }

  li + li.live::after {
    width: var(--space-2);
    border-radius: var(--radius-pill);
    background: var(--color-accent);
    animation: run var(--motion-working) linear infinite;
  }

  @keyframes run {
    from {
      opacity: 0;
      transform: translateX(0);
    }

    30% {
      opacity: 1;
    }

    to {
      opacity: 0;
      transform: translateX(var(--space-4));
    }
  }

  .stage {
    display: flex;
    align-items: center;
    gap: var(--space-2);
    min-width: 0;
    padding: var(--space-2) var(--space-3);
    border: 1px solid var(--color-border);
    border-radius: var(--radius-md);
    background: var(--color-bg);
    transition: border-color var(--motion-slow) var(--ease-standard);
  }

  .face {
    display: inline-flex;
    padding: var(--space-1);
    border-radius: var(--radius-pill);
    background: var(--color-surface-raised);
    color: var(--color-text-muted);
  }

  .said {
    display: flex;
    flex-direction: column;
    min-width: 0;
    line-height: 1.3;
  }

  b {
    display: -webkit-box;
    overflow: hidden;
    font-size: var(--text-sm);
    -webkit-box-orient: vertical;
    -webkit-line-clamp: 2;
    line-clamp: 2;
  }

  small {
    overflow: hidden;
    color: var(--color-text-muted);
    font-size: var(--text-xs);
  }

  .on {
    border-color: var(--color-accent);
    background: var(--color-accent-soft);
  }

  .on .face {
    background: var(--color-accent);
    color: var(--color-on-accent);
  }

  .done .face {
    background: var(--color-accent-soft);
    color: var(--color-accent-text);
  }

  .stuck {
    border-color: var(--color-danger);
  }

  .stuck .face {
    background: var(--color-danger-soft);
    color: var(--color-danger);
  }
</style>
