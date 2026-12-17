<script lang="ts">
  // The files exported for evaluation (V2 LEARNING-015), in Settings > Web and memory: where they are, how big, and a way to delete one (after a
  // second click) or all of them. They are anonymised copies of a conversation, kept on this machine only and never sent. Deleting needs the
  // configurator right: a session without it reads the list and is told so. Deleting a conversation deletes its exports too.
  import { onMount } from "svelte";
  import { api } from "../lib/api";
  import { formatBytes } from "../lib/format";
  import { language, t } from "../lib/messages";
  import { loadRights, may } from "../lib/rights.svelte";
  import { explainError } from "../lib/session_rights";

  type Item = { name: string; size: number; created: string };

  let items = $state<Item[] | null>(null);
  let folder = $state("");
  const configure = $derived(may());
  let asking = $state(""); // the name being confirmed, or "*" for all of them
  let busy = $state(false);
  let notice = $state("");
  let problem = $state("");

  const lang = language();
  const moment = (iso: string): string => new Date(iso).toLocaleString(lang, { dateStyle: "medium", timeStyle: "short" });

  async function load(): Promise<void> {
    try {
      const answer = await api<{ trajectories: Item[]; folder: string }>("GET", "/learning/trajectories");
      items = answer.trajectories;
      folder = answer.folder;
    } catch (cause) {
      problem = explainError(cause);
    }
  }

  async function remove(name: string): Promise<void> {
    busy = true;
    problem = notice = "";
    try {
      if (name === "*") notice = t("traj.deleted_all", (await api<{ deleted: number }>("DELETE", "/learning/trajectories")).deleted);
      else {
        await api("DELETE", "/learning/trajectories/" + encodeURIComponent(name));
        notice = t("traj.deleted", name);
      }
      asking = "";
      await load();
    } catch (cause) {
      problem = explainError(cause);
    }
    busy = false;
  }

  onMount(() => {
    void load();
    void loadRights();
  });
</script>

<section class="exports" aria-labelledby="traj-title">
  <h2 id="traj-title">{t("traj.title")}</h2>
  <p class="muted">{t("traj.intro")}</p>
  {#if items === null}
    {#if problem}<p class="problem" role="alert">{problem}</p>{/if}
  {:else}
    {#if items.length === 0}
      <p>{t("traj.none")}</p>
    {:else}
      <ul class="plain" aria-label={t("traj.title")}>
        {#each items as item (item.name)}
          <li>
            <span class="name">{item.name}</span> <span class="muted">{formatBytes(item.size, lang)} · {moment(item.created)}</span>
            {#if configure}
              <span class="actions">
                {#if asking === item.name}
                  <span>{t("traj.delete_confirm", item.name)}</span>
                  <button type="button" class="button danger" disabled={busy} onclick={() => remove(item.name)}>{t("upkeep.delete_yes")}</button>
                  <button type="button" class="button" onclick={() => (asking = "")}>{t("chat.cancel")}</button>
                {:else}
                  <button type="button" class="button quiet danger" disabled={busy} onclick={() => (asking = item.name)}>{t("traj.delete")}<span class="visually-hidden"> {item.name}</span></button>
                {/if}
              </span>
            {/if}
          </li>
        {/each}
      </ul>
      {#if configure}
        {#if asking === "*"}
          <div class="actions">
            <span>{t("traj.delete_all_confirm", items.length)}</span>
            <button type="button" class="button danger" disabled={busy} onclick={() => remove("*")}>{t("upkeep.delete_yes")}</button>
            <button type="button" class="button" onclick={() => (asking = "")}>{t("chat.cancel")}</button>
          </div>
        {:else}
          <p><button type="button" class="button quiet danger" disabled={busy} onclick={() => (asking = "*")}>{t("traj.delete_all")}</button></p>
        {/if}
      {:else}
        <p class="muted">{t("traj.read_only")}</p>
      {/if}
    {/if}
    {#if folder}<p class="muted">{t("traj.folder", folder)}</p>{/if}
    {#if notice}<p class="notice" role="status">{notice}</p>{/if}
    {#if problem}<p class="problem" role="alert">{problem}</p>{/if}
  {/if}
</section>

<style>
  .exports {
    display: flex;
    flex-direction: column;
    gap: var(--space-2);
  }

  h2,
  p {
    margin: 0;
  }

  h2 {
    font-size: var(--text-lg);
  }

  .muted {
    color: var(--color-text-muted);
    font-size: var(--text-sm);
    overflow-wrap: anywhere;
  }

  .problem {
    color: var(--color-danger);
  }

  .notice {
    color: var(--color-accent-text);
  }

  .name {
    overflow-wrap: anywhere;
  }

  .plain {
    display: flex;
    flex-direction: column;
    gap: var(--space-2);
    margin: 0;
    padding: 0;
    list-style: none;
  }

  .actions {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: var(--space-2);
  }
</style>
