<script lang="ts">
  // Workspaces (V2 UI-006; OBS-004, X-1, X-2): what runs or waits outside the conversations. GET /diagnostics gives the counts and the leftovers (read-only:
  // nothing is stopped or repaired by reading it); GET /ephemeral-workspaces the copies a task works in, whose changes are read on demand; GET
  // /docker-workspaces whether Docker answers and the workspaces made with it. Writing the changes into the project, removing a workspace and the
  // cleanup of leftover containers are for a session with the configurator right (the buttons are not drawn otherwise) and ask a second click.
  import { onMount } from "svelte";
  import { api, ApiError } from "../lib/api";
  import { loadRights, may } from "../lib/rights.svelte";
  import { countOf, textOr, type Diagnostics } from "../lib/diagnostics";
  import { formatBytes, formatMoment } from "../lib/format";
  import { language, t, type MessageKey } from "../lib/messages";

  type Ephemeral = { id: string; kind: string; original: string; work: string; branch: string; label: string; opened: string };
  type Changes = { added: string[]; changed: string[]; deleted: string[]; conflicts: string[] };
  type DockerView = {
    docker: { available: boolean; reason: string; message: string; version: string };
    image: string;
    network: boolean;
    workspaces: { id: string; folder: string; source: string; label: string; opened: string }[];
    containers: { id: string }[];
  };

  const lang = language();
  let summary = $state<Diagnostics | null>(null);
  let ephemeral = $state<Ephemeral[] | null>(null);
  let docker = $state<DockerView | null>(null);
  let changes = $state<{ id: string; files: Changes } | null>(null);
  let confirming = $state(""); // "merge:<id>", "delete:<id>", "docker:<id>" or "cleanup": the action waiting for its second click
  const canConfigure = $derived(may());
  let busy = $state(false);
  let problem = $state("");
  let notice = $state("");

  function explain(cause: unknown): string {
    if (cause instanceof ApiError) {
      if (cause.code === "configurator") return t("diag.not_here");
      return cause.message || (cause.code === "unreachable" ? t("error.unreachable") : t("error.generic", cause.code));
    }
    return t("error.generic", String(cause));
  }

  async function load(): Promise<void> {
    // Each one is shown as it comes: Docker takes a second or two to say that it is not there, and the copies of a project do not wait for it.
    const answers = await Promise.allSettled([
      api<Diagnostics>("GET", "/diagnostics").then((answer) => (summary = answer)),
      api<{ workspaces: Ephemeral[] }>("GET", "/ephemeral-workspaces").then((answer) => (ephemeral = answer.workspaces)),
      api<DockerView>("GET", "/docker-workspaces").then((answer) => (docker = answer)),
    ]);
    const failed = answers.find((answer) => answer.status === "rejected");
    problem = failed ? explain((failed as PromiseRejectedResult).reason) : "";
  }

  async function act(action: () => Promise<void>): Promise<void> {
    if (busy) return;
    busy = true;
    problem = "";
    notice = "";
    try {
      await action();
    } catch (cause) {
      problem = explain(cause);
    }
    confirming = "";
    busy = false;
  }

  const path = (id: string): string => `/ephemeral-workspaces/${encodeURIComponent(id)}`;
  const changeCount = (files: Changes): number => files.added.length + files.changed.length + files.deleted.length;

  const showChanges = (item: Ephemeral): Promise<void> =>
    changes?.id === item.id
      ? Promise.resolve(void (changes = null))
      : act(async () => {
          changes = { id: item.id, files: await api<Changes>("GET", path(item.id) + "/changes") };
        });

  const merge = (item: Ephemeral): Promise<void> =>
    act(async () => {
      const done = await api<{ applied: unknown; conflicts: unknown; refused: unknown }>("POST", path(item.id) + "/merge", {});
      notice = t("diag.merged", countOf(done.applied), countOf(done.conflicts), countOf(done.refused));
      changes = null;
      await load();
    });

  const removeEphemeral = (item: Ephemeral): Promise<void> =>
    act(async () => {
      await api("DELETE", path(item.id));
      notice = t("diag.removed");
      if (changes?.id === item.id) changes = null;
      await load();
    });

  const removeDocker = (id: string): Promise<void> =>
    act(async () => {
      await api("DELETE", `/docker-workspaces/${encodeURIComponent(id)}`);
      notice = t("diag.removed");
      await load();
    });

  const cleanup = (): Promise<void> =>
    act(async () => {
      const done = await api<{ removed: unknown }>("POST", "/docker-workspaces/cleanup", {});
      notice = t("diag.cleaned", countOf(done.removed));
      await load();
    });

  onMount(() => {
    void load();
    void loadRights();
  });
</script>

{#snippet confirm(key: string, question: string, yes: string, run: () => Promise<void>)}
  {#if confirming === key}
    <span class="confirm" role="group" aria-label={question}>
      <span>{question}</span>
      <button type="button" class="button danger" disabled={busy} onclick={run}>{yes}</button>
      <button type="button" class="button" onclick={() => (confirming = "")}>{t("chat.cancel")}</button>
    </span>
  {/if}
{/snippet}

<section class="workspaces" aria-labelledby="ws-title">
  <h2 id="ws-title">{t("diag.ws_title")}</h2>
  <p class="muted">{t("diag.ws_intro")}</p>
  {#if problem}<p class="problem" role="alert">{problem}</p>{/if}
  <p class="notice" role="status">{notice}</p>

  {#if summary}
    <ul class="figures" aria-label={t("diag.summary")}>
      <li>{t("diag.sum_jobs", summary.jobs.count, summary.jobs.running)}</li>
      <li>{t("diag.sum_ephemeral", summary.ephemeral.count, formatBytes(summary.ephemeral.bytes, lang) || "0")}</li>
      <li>{summary.docker.available ? t("diag.sum_docker_on", summary.docker.count) : t("diag.sum_docker_off")}</li>
    </ul>
    {@const leftovers = [...summary.jobs.leftovers, ...summary.ephemeral.leftovers, ...summary.docker.leftovers]}
    {#if leftovers.length === 0}
      <p class="muted">{t("diag.no_leftover")}</p>
    {:else}
      <details>
        <summary>{t("diag.leftovers", leftovers.length)}</summary>
        <p class="muted">{t("diag.leftovers_help")}</p>
        <ul class="plain">
          {#each leftovers as item, index (index)}<li>{textOr("diag.leftover.", item.kind)} <code>{item.id}</code></li>{/each}
        </ul>
      </details>
    {/if}
  {:else if !problem}
    <p class="muted">{t("diag.loading")}</p>
  {/if}

  <h3>{t("diag.ephemeral_title")}</h3>
  <p class="muted">{t("diag.ephemeral_intro")}</p>
  {#if ephemeral && ephemeral.length === 0}
    <p class="muted">{t("diag.ephemeral_none")}</p>
  {:else if ephemeral}
    <ul class="cards" aria-label={t("diag.ephemeral_title")}>
      {#each ephemeral as item (item.id)}
        <li class="card">
          <p class="line"><strong>{item.label || item.id}</strong><span class="tag">{t(item.kind === "worktree" ? "diag.kind_worktree" : "diag.kind_copy")}</span></p>
          <p class="muted path">{t("diag.from", item.original)}{#if item.branch}{" "}· {t("diag.branch", item.branch)}{/if} · {t("diag.opened", formatMoment(item.opened, language()))}</p>
          <div class="line">
            <button type="button" class="button" aria-expanded={changes?.id === item.id} disabled={busy} onclick={() => showChanges(item)}>{changes?.id === item.id ? t("diag.changes_hide") : t("diag.changes_show")}<span class="visually-hidden"> {item.label || item.id}</span></button>
            {#if canConfigure && confirming !== "merge:" + item.id && confirming !== "delete:" + item.id}
              <button type="button" class="button" disabled={busy} onclick={() => (confirming = "merge:" + item.id)}>{t("diag.merge")}</button>
              <button type="button" class="button quiet danger" disabled={busy} onclick={() => (confirming = "delete:" + item.id)}>{t("diag.remove")}<span class="visually-hidden"> {item.label || item.id}</span></button>
            {/if}
            {@render confirm("merge:" + item.id, t("diag.merge_confirm"), t("diag.merge_yes"), () => merge(item))}
            {@render confirm("delete:" + item.id, t("diag.remove_confirm"), t("diag.remove_yes"), () => removeEphemeral(item))}
          </div>
          {#if changes?.id === item.id}
            {@const files = changes.files}
            {#if changeCount(files) === 0}
              <p class="muted">{t("diag.changes_none")}</p>
            {:else}
              <ul class="plain files">
                {#each [["added", files.added], ["changed", files.changed], ["deleted", files.deleted]] as [kind, list] (kind)}
                  {#each list as file (file)}
                    <li><span class="what">{t(("diag.change." + kind) as MessageKey)}</span> <code>{file}</code>{#if files.conflicts.includes(file as string)}{" "}<strong>{t("diag.conflict")}</strong>{/if}</li>
                  {/each}
                {/each}
              </ul>
              {#if files.conflicts.length}<p class="muted">{t("diag.conflicts_help")}</p>{/if}
            {/if}
          {/if}
        </li>
      {/each}
    </ul>
  {/if}

  <h3>{t("diag.docker_title")}</h3>
  {#if docker}
    {#if docker.docker.available}
      <p class="muted">{docker.docker.version ? t("diag.docker_on", docker.docker.version, docker.image) : t("diag.docker_on_unversioned", docker.image)} · {docker.network ? t("diag.docker_network_on") : t("diag.docker_network_off")}</p>
    {:else}
      <p class="muted">{t("diag.docker_off")}{#if docker.docker.message}{" "}{docker.docker.message}{/if}</p>
    {/if}
    {#if docker.workspaces.length === 0}
      <p class="muted">{t("diag.docker_none")}</p>
    {:else}
      <ul class="cards" aria-label={t("diag.docker_title")}>
        {#each docker.workspaces as item (item.id)}
          <li class="card">
            <p class="line"><strong>{item.label || item.id}</strong><span class="tag">{t(item.source === "ephemeral" ? "diag.source_ephemeral" : "diag.source_project")}</span></p>
            <p class="muted path">{item.folder} · {t("diag.opened", formatMoment(item.opened, language()))}</p>
            {#if canConfigure}
              <div class="line">
                {#if confirming !== "docker:" + item.id}
                  <button type="button" class="button quiet danger" disabled={busy} onclick={() => (confirming = "docker:" + item.id)}>{t("diag.remove")}<span class="visually-hidden"> {item.label || item.id}</span></button>
                {/if}
                {@render confirm("docker:" + item.id, t("diag.docker_remove_confirm"), t("diag.remove_yes"), () => removeDocker(item.id))}
              </div>
            {/if}
          </li>
        {/each}
      </ul>
    {/if}
    {#if docker.docker.available}
      <p class="muted">{t("diag.containers", docker.containers.length)}</p>
      {#if canConfigure}
        <div class="line">
          {#if confirming !== "cleanup"}<button type="button" class="button" disabled={busy} onclick={() => (confirming = "cleanup")}>{t("diag.cleanup")}</button>{/if}
          {@render confirm("cleanup", t("diag.cleanup_confirm"), t("diag.cleanup_yes"), cleanup)}
        </div>
      {/if}
    {/if}
  {:else if !problem}
    <p class="muted">{t("diag.loading")}</p>
  {/if}
</section>

<style>
  .workspaces,
  .card {
    display: flex;
    flex-direction: column;
    gap: var(--space-2);
  }

  .workspaces {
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

  .notice:empty {
    margin-top: calc(-1 * var(--space-2)); /* nothing to say: no hole in its place */
  }

  .notice {
    color: var(--color-accent-text);
    font-size: var(--text-sm);
  }

  .figures {
    display: flex;
    flex-wrap: wrap;
    gap: var(--space-2) var(--space-4);
    margin: 0;
    padding: 0;
    list-style: none;
  }

  .cards,
  .plain {
    display: flex;
    flex-direction: column;
    gap: var(--space-2);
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

  .path,
  code {
    overflow-wrap: anywhere;
  }

  .tag {
    padding: 0 var(--space-2);
    border: 1px solid var(--color-border-strong);
    border-radius: var(--radius-pill);
    font-size: var(--text-xs);
    font-weight: 600;
  }

  .what {
    color: var(--color-text-muted);
    font-size: var(--text-sm);
  }

</style>
