<script lang="ts">
  // One agent of a team: its part, what it is doing now, what it used, what it left, and what the person can decide about it. The parent sends the
  // actions (`act`), this card keeps only what is typed in it.
  import { language, t, type MessageKey } from "../lib/messages";
  import { canRetry, heldLines, workTime, type TeamRun, type TeamWorker } from "../lib/team";
  import FileChanges from "./FileChanges.svelte";
  import Icon from "./Icon.svelte";

  let {
    run,
    worker,
    allowed,
    busy,
    act,
  }: { run: TeamRun; worker: TeamWorker; allowed: boolean; busy: boolean; act: (action: string, body: object) => Promise<boolean> } = $props();

  let sending = $state(false); // the box « what it should change » is open
  let why = $state("");

  const working = $derived(run.phase === "working" && worker.state === "running");
  const moving = $derived(working && run.state === "running" && !worker.paused && !worker.waits_for_helpers && !worker.to_review);
  const actions = $derived(Object.values(worker.tools).reduce((sum, times) => sum + times, 0));
  const helped = $derived(run.workers.find((other) => other.id === worker.helps)?.title ?? worker.helps);
  const money = (value: number): string => new Intl.NumberFormat(language(), { style: "currency", currency: "USD", maximumFractionDigits: 3 }).format(value);
  const count = (value: number): string => new Intl.NumberFormat(language()).format(value);

  async function sendBack(): Promise<void> {
    if (await act("retry", { worker: worker.id, hint: why })) {
      sending = false;
      why = "";
    }
  }
</script>

<li class="agent" class:helper={worker.helps !== ""} class:moving>
  <p class="line">
    <span class="face"><Icon name="agents" size={18} /></span>
    <strong>{worker.title}</strong>
    {#if worker.profile_name}<span class="chip">{worker.profile_name}</span>{/if}
    <span class={"tag " + worker.state}>
      {#if worker.paused}{t("team.paused")}{:else if worker.waits_for_helpers}{t("team.waits_helpers")}{:else if worker.to_review}{t("team.to_read")}{:else}{t(("tstate." + worker.state) as MessageKey)}{/if}
    </span>
    {#if worker.helps}<span class="muted">{t("team.helps", helped)}</span>{/if}
    <span class="grow"></span>
    {#if working && !run.on_hold && !worker.waits_for_helpers && !worker.to_review}
      {#if worker.paused}
        {#if allowed}<button type="button" class="button quiet small" disabled={busy} onclick={() => act("resume", { worker: worker.id })}><Icon name="play" size={16} />{t("team.resume")}<span class="visually-hidden"> {worker.title}</span></button>{/if}
      {:else}
        <button type="button" class="button quiet small" disabled={busy} onclick={() => act("pause", { worker: worker.id })}><Icon name="pause" size={16} />{t("team.pause")}<span class="visually-hidden"> {worker.title}</span></button>
      {/if}
    {/if}
  </p>

  {#if moving && worker.doing}
    <p class="doing"><span class="dots" aria-hidden="true"><i></i><i></i><i></i></span>{worker.doing}</p>
  {/if}

  <p class="muted">
    {worker.write_set.includes(".") ? t("team.writes_all") : worker.write_set.length > 0 ? t("team.writes", worker.write_set.join(", ")) : t("team.profile_reads")}{#if worker.depends_on.length > 0}{" "}· {t("team.after", worker.depends_on.join(", "))}{/if}
  </p>

  {#if worker.steps > 0 || worker.seconds > 0}
    <p class="figures">
      <span>{t("team.worker_steps", worker.steps, worker.attempts)}</span>
      {#if worker.seconds > 0}<span title={t("team.fig_time")}>{workTime(worker.seconds)}</span>{/if}
      {#if worker.tokens_written > 0}<span>{t("team.fig_tokens", count(worker.tokens_written))}</span>{/if}
      {#if worker.context_tokens > 0}<span>{t("team.fig_context", count(worker.context_tokens))}</span>{/if}
      {#if actions > 0}<span title={Object.entries(worker.tools).map(([name, times]) => `${name} × ${times}`).join(", ")}>{t("team.fig_tools", actions)}</span>{/if}
      {#if worker.model}<span>{worker.model}</span>{/if}
      {#if worker.spent > 0}<span title={t("team.fig_spent")}>{money(worker.spent)}</span>{/if}
      {#if worker.machine}<span>{worker.machine}</span>{/if}
      {#if worker.merged.length > 0}<span title={worker.merged.join(", ")}>{t("team.fig_files", worker.merged.length)}</span>{/if}
    </p>
  {/if}

  {#each heldLines(worker) as line (line)}<p class="warn">{t("team.held", line)}</p>{/each}
  {#if worker.error}<p class="warn">{worker.error}</p>{/if}

  {#if worker.to_review}
    <div class="review">
      <p><strong>{t("team.read_it", worker.to_review.files.length)}</strong></p>
      <FileChanges workspace={worker.workspace} files={worker.to_review.files} />
      {#if allowed}
        {#if sending}
          <form onsubmit={(event) => { event.preventDefault(); void sendBack(); }}>
            <label>{t("team.send_back_why")}<textarea rows="2" bind:value={why}></textarea></label>
            <span class="line">
              <button type="submit" class="button primary" disabled={busy || !why.trim()}>{t("team.send_back")}</button>
              <button type="button" class="button" onclick={() => (sending = false)}>{t("chat.cancel")}</button>
            </span>
          </form>
        {:else}
          <span class="line">
            <button type="button" class="button primary" disabled={busy} onclick={() => act("accept", { worker: worker.id })}>{t("team.accept")}<span class="visually-hidden"> {worker.title}</span></button>
            <button type="button" class="button" disabled={busy} onclick={() => (sending = true)}>{t("team.send_back")}<span class="visually-hidden"> {worker.title}</span></button>
          </span>
        {/if}
      {/if}
    </div>
  {/if}

  {#if allowed && canRetry(worker) && !worker.helps}
    <span class="line">
      <button type="button" class="button" disabled={busy} onclick={() => act("retry", { worker: worker.id })}>{t("team.retry")}<span class="visually-hidden"> {worker.title}</span></button>
      <button type="button" class="button" disabled={busy} onclick={() => act("drop", { worker: worker.id })}>{t("team.drop")}<span class="visually-hidden"> {worker.title}</span></button>
    </span>
  {/if}

  {#if worker.report || worker.log.length > 0 || worker.conversation}
    <div class="more">
      {#if worker.report}<details><summary>{t("team.report")}</summary><p class="report">{worker.report}</p></details>{/if}
      {#if worker.log.length > 0}<details><summary>{t("team.log")}</summary><ul class="log">{#each worker.log as line, index (index)}<li>{line}</li>{/each}</ul></details>{/if}
      {#if worker.conversation}<a href={"#/chat/" + encodeURIComponent(worker.conversation)}>{t("team.open_conversation")}</a>{/if}
    </div>
  {/if}
</li>

<style>
  .agent {
    display: flex;
    flex-direction: column;
    gap: var(--space-2);
    padding: var(--space-3);
    border: 1px solid var(--color-border);
    border-radius: var(--radius-md);
    background: var(--color-bg);
    transition: border-color var(--motion-slow) var(--ease-standard);
  }

  .agent.moving {
    border-color: var(--color-agent);
  }

  .agent.helper {
    margin-left: var(--space-5);
    border-style: dashed;
  }

  p {
    margin: 0;
  }

  .line,
  .figures,
  .more {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: var(--space-2);
  }

  .grow {
    flex: 1;
  }

  .face {
    display: inline-flex;
    padding: var(--space-1);
    border-radius: var(--radius-sm);
    background: var(--color-surface-raised);
    color: var(--color-agent);
  }

  .muted {
    color: var(--color-text-muted);
    font-size: var(--text-sm);
  }

  .chip {
    padding: 0 var(--space-2);
    border-radius: var(--radius-pill);
    background: var(--color-surface-raised);
    color: var(--color-text-muted);
    font-size: var(--text-xs);
  }

  .tag {
    padding: 0 var(--space-2);
    border: 1px solid var(--color-border-strong);
    border-radius: var(--radius-pill);
    font-size: var(--text-xs);
    font-weight: 600;
  }

  .tag.running {
    border-color: var(--color-accent);
    color: var(--color-accent-text);
  }

  .tag.failed,
  .tag.blocked {
    border-color: var(--color-danger);
    color: var(--color-danger);
  }

  .doing {
    overflow: hidden;
    color: var(--color-text);
    font-size: var(--text-sm);
    text-overflow: ellipsis;
    white-space: nowrap;
  }

  .figures span {
    padding-right: var(--space-2);
    border-right: 1px solid var(--color-border);
    color: var(--color-text-muted);
    font-size: var(--text-xs);
    font-variant-numeric: tabular-nums;
  }

  .figures span:last-child {
    border-right: 0;
  }

  .small {
    display: inline-flex;
    align-items: center;
    gap: var(--space-1);
    padding: var(--space-1) var(--space-3);
    font-size: var(--text-sm);
  }

  .warn {
    padding: var(--space-2) var(--space-3);
    border-radius: var(--radius-sm);
    background: var(--color-warning-soft);
    font-size: var(--text-sm);
  }

  .review {
    display: flex;
    flex-direction: column;
    gap: var(--space-2);
    padding: var(--space-3);
    border-radius: var(--radius-sm);
    background: var(--color-waiting-soft);
  }

  .log {
    margin: 0;
    padding-left: var(--space-5);
    font-size: var(--text-sm);
  }

  .more {
    align-items: flex-start;
    gap: var(--space-4);
    font-size: var(--text-sm);
  }

  summary {
    color: var(--color-accent-text);
    cursor: pointer;
  }

  .report {
    padding-top: var(--space-2);
    white-space: pre-wrap;
  }

  form,
  label {
    display: flex;
    flex-direction: column;
    gap: var(--space-2);
    font-weight: 600;
  }

  textarea {
    width: 100%;
    padding: var(--space-2) var(--space-3);
    border: 1px solid var(--color-border-strong);
    border-radius: var(--radius-md);
    background: var(--color-bg);
    font-weight: 400;
  }
</style>
