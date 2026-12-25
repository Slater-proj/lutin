<script lang="ts">
  // The followed jobs (V2 X-3, API-003, UI-006): the long commands the model started with `suivre`, as GET /jobs gives them. The end of a job's
  // output is read on demand (GET /jobs/{id}); stopping one is for a session with the configurator right (the button is not drawn otherwise, and
  // the server refuses it anyway) and asks a second click first. The list is read again every 2 s while a job runs, never otherwise.
  import { onMount } from "svelte";
  import { api, ApiError } from "../lib/api";
  import { loadRights, may } from "../lib/rights.svelte";
  import { duration, jobOutcome, pollDelay, startedAt, type FollowedJob } from "../lib/diagnostics";
  import { language, t, type MessageKey } from "../lib/messages";

  let { compact = false }: {
    /** Among other things that run: a smaller heading, and nothing at all when nothing was launched. */
    compact?: boolean;
  } = $props();

  const lang = language();
  let jobs = $state<FollowedJob[] | null>(null);
  let shown = $state<FollowedJob | null>(null); // the job whose output is open
  let cancelling = $state("");
  const canConfigure = $derived(may());
  let busy = $state(false);
  let problem = $state(""); // why the last action was refused: it stays until the next one
  let unread = $state(""); // why the jobs could not be read: gone with the next reading
  let timer: ReturnType<typeof setTimeout> | undefined;
  let alive = true; // the screen is open: a read still on its way when it closes sets no new timer

  function explain(cause: unknown): string {
    if (cause instanceof ApiError) {
      if (cause.code === "configurator") return t("diag.not_here");
      return cause.message || (cause.code === "unreachable" ? t("error.unreachable") : t("error.generic", cause.code));
    }
    return t("error.generic", String(cause));
  }

  const one = (id: string): Promise<FollowedJob> => api<FollowedJob>("GET", `/jobs/${encodeURIComponent(id)}`);

  async function load(): Promise<void> {
    clearTimeout(timer);
    try {
      jobs = (await api<{ jobs: FollowedJob[] }>("GET", "/jobs")).jobs;
      if (shown) shown = await one(shown.id);
      unread = "";
    } catch (cause) {
      unread = explain(cause);
    }
    const delay = pollDelay(jobs ?? []);
    if (alive && delay !== null) timer = setTimeout(() => void load(), delay);
  }

  async function act(action: () => Promise<void>): Promise<void> {
    if (busy) return;
    busy = true;
    problem = "";
    try {
      await action();
    } catch (cause) {
      problem = explain(cause);
    }
    busy = false;
  }

  const toggle = (job: FollowedJob): Promise<void> =>
    shown?.id === job.id
      ? Promise.resolve(void (shown = null))
      : act(async () => {
          shown = await one(job.id);
        });

  const cancel = (job: FollowedJob): Promise<void> =>
    act(async () => {
      await api<FollowedJob>("POST", `/jobs/${encodeURIComponent(job.id)}/cancel`, {});
      cancelling = "";
      await load();
    });

  onMount(() => {
    void load();
    void loadRights();
    return () => {
      alive = false;
      clearTimeout(timer);
    };
  });
</script>

{#if !compact || problem || unread || jobs?.length}
<section class="followed" aria-labelledby="followed-title">
  {#if compact}<h3 id="followed-title">{t("diag.jobs_title")}</h3>{:else}<h2 id="followed-title">{t("diag.jobs_title")}</h2>{/if}
  <p class="muted">{t("diag.jobs_intro")}</p>
  {#if problem || unread}<p class="problem" role="alert">{problem || unread}</p>{/if}
  {#if jobs === null}
    {#if !unread}<p class="muted">{t("diag.loading")}</p>{/if}
  {:else if jobs.length === 0}
    <p class="empty">{t("diag.jobs_none")}</p>
  {:else}
    <ul class="cards" aria-label={t("diag.jobs_title")}>
      {#each jobs as job (job.id)}
        {@const outcome = jobOutcome(job)}
        <li class="card">
          <p class="line"><code class="command">{job.command}</code><span class={"tag " + outcome}>{t(("diag.outcome." + outcome) as MessageKey)}</span></p>
          <p class="muted">
            {job.id} · {t("diag.started", startedAt(job.started))} · {job.running ? t("diag.running_for", duration(job.seconds, lang)) : t("diag.lasted", duration(job.seconds, lang))}{#if job.exit !== null && job.exit !== undefined}{" "}· {t("diag.exit", job.exit)}{/if}
          </p>
          <p class="muted folder">{job.folder}</p>
          <div class="line">
            <button type="button" class="button" aria-expanded={shown?.id === job.id} disabled={busy} onclick={() => toggle(job)}>{shown?.id === job.id ? t("diag.output_hide") : t("diag.output_show")}<span class="visually-hidden"> {job.id}</span></button>
            {#if job.conversation}<a class="button quiet" href={"#/chat/" + job.conversation}>{t("diag.see_conversation")}</a>{/if}
            {#if job.running && canConfigure}
              {#if cancelling === job.id}
                <span class="confirm" role="group" aria-label={t("diag.cancel_confirm")}>
                  <span>{t("diag.cancel_confirm")}</span>
                  <button type="button" class="button danger" disabled={busy} onclick={() => cancel(job)}>{t("diag.cancel_yes")}</button>
                  <button type="button" class="button" onclick={() => (cancelling = "")}>{t("chat.cancel")}</button>
                </span>
              {:else}
                <button type="button" class="button" disabled={busy} onclick={() => (cancelling = job.id)}>{t("diag.cancel")}<span class="visually-hidden"> {job.id}</span></button>
              {/if}
            {/if}
          </div>
          {#if shown?.id === job.id}
            <pre class="output" aria-label={t("diag.output_label", job.id)}>{shown.output || t("diag.output_empty")}</pre>
          {/if}
        </li>
      {/each}
    </ul>
  {/if}
</section>
{/if}

<style>
  .followed,
  .card {
    display: flex;
    flex-direction: column;
    gap: var(--space-2);
  }

  .followed {
    gap: var(--space-3);
  }

  h2,
  h3,
  p {
    margin: 0;
  }

  h2 {
    font-size: var(--text-lg);
  }

  h3 {
    font-size: var(--text-md);
  }

  .muted {
    color: var(--color-text-muted);
    font-size: var(--text-sm);
  }

  .problem {
    color: var(--color-danger);
  }

  .cards {
    display: flex;
    flex-direction: column;
    gap: var(--space-3);
    margin: 0;
    padding: 0;
    list-style: none;
  }

  .card {
    position: relative; /* the positioned texts inside (hidden for the eyes) scroll with it, never lengthen an outer area */
    padding: var(--space-3);
    border: 1px solid var(--color-border);
    border-radius: var(--radius-md);
    background: var(--color-bg);
  }

  .line {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: var(--space-2);
  }

  .command,
  .folder {
    overflow-wrap: anywhere;
  }

  .tag {
    padding: 0 var(--space-2);
    border: 1px solid var(--color-border-strong);
    border-radius: var(--radius-pill);
    font-size: var(--text-xs);
    font-weight: 600;
  }

  .tag.running {
    background: var(--color-accent-soft);
  }

  .tag.failed,
  .tag.lost,
  .tag.timeout {
    background: var(--color-warning-soft);
  }

  .output {
    margin: 0;
    padding: var(--space-2);
    overflow: auto;
    border-radius: var(--radius-md);
    background: var(--color-surface);
    font-family: var(--font-mono);
    font-size: var(--text-sm);
    white-space: pre-wrap;
  }
</style>
