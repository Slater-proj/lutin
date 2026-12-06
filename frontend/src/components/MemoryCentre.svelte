<script lang="ts">
  // The memory centre (ADR 0023, UI-002) in Settings › Knowledge, once the data update M-4 is done: the durable memory one note at a time, searched
  // by words; where each note comes from and every version (who wrote it, from where, why); change, forget, put back an older version, or delete
  // for real after a confirmation that says it cannot be undone. Everything is written by the server (memory_store), which refuses a secret.
  import { onMount } from "svelte";
  import { api, ApiError } from "../lib/api";
  import { t, type MessageKey } from "../lib/messages";
  import Proposals from "./Proposals.svelte";
  import MemoryDoctor from "./MemoryDoctor.svelte";
  import MemoryTransfer from "./MemoryTransfer.svelte";
  import MessageSearch from "./MessageSearch.svelte";

  type Memory = { id: string; kind: string; text: string; status: string; created_at: string; version: number; scope: string; project: string };
  type State = { text: string; status: string } | null;
  type Version = { version: number; author: string; source: string; reason: string; time: string; before: State; after: State };

  let list = $state<Memory[] | null>(null);
  let forgotten = $state(false);
  let words = $state("");
  let text = $state("");
  let open = $state("");
  let history = $state<Version[]>([]);
  let editing = $state("");
  let draft = $state("");
  let purging = $state("");
  let busy = $state(false);
  let problem = $state("");

  /** The last part of a project's path: what the person calls the folder. */
  const folderName = (path: string): string => path.replace(/[\/]+$/, "").split(/[\/]/).pop() || path;

  function explain(cause: unknown): string {
    if (cause instanceof ApiError) return cause.message || (cause.code === "unreachable" ? t("error.unreachable") : t("error.generic", cause.code));
    return t("error.generic", String(cause));
  }

  async function act(action: () => Promise<void>): Promise<void> {
    busy = true;
    problem = "";
    try {
      await action();
    } catch (cause) {
      problem = explain(cause);
    }
    busy = false;
  }

  async function reload(): Promise<void> {
    const query = words.trim() ? "?scope=all&q=" + encodeURIComponent(words.trim()) : forgotten ? "?scope=all&status=deleted" : "?scope=all"; // the notes of the projects too: what the model keeps while a project is open
    list = (await api<{ memories: Memory[] }>("GET", "/memories" + query)).memories;
  }

  const load = (): Promise<void> => act(reload);
  const find = (event: SubmitEvent): Promise<void> => {
    event.preventDefault();
    return load();
  };
  const add = (event: SubmitEvent): Promise<void> => {
    event.preventDefault();
    return act(async () => {
      await api("POST", "/memories", { text });
      text = "";
      await reload();
    });
  };
  const save = (memory: Memory): Promise<void> =>
    act(async () => {
      await api("PATCH", `/memories/${memory.id}`, { text: draft });
      editing = "";
      await reload();
    });
  const forget = (memory: Memory): Promise<void> =>
    act(async () => {
      await api("DELETE", `/memories/${memory.id}`);
      await reload();
    });
  const restore = (memory: Memory, version: number): Promise<void> =>
    act(async () => {
      await api("POST", `/memories/${memory.id}/restore`, { version });
      open = "";
      await reload();
    });
  const purge = (memory: Memory): Promise<void> =>
    act(async () => {
      await api("POST", `/memories/${memory.id}/purge`, { confirm: true });
      purging = "";
      await reload();
    });
  const showHistory = (memory: Memory): Promise<void> =>
    act(async () => {
      if (open === memory.id) {
        open = "";
        return;
      }
      history = (await api<{ history: Version[] }>("GET", `/memories/${memory.id}`)).history;
      open = memory.id;
    });

  const kind = (name: string): string => t(("mcentre.kind." + name) as MessageKey);
  const author = (name: string): string => t(("mcentre.by." + name) as MessageKey);

  onMount(() => {
    void load();
  });
</script>

<section class="memory-centre" aria-labelledby="mcentre-title">
  <h3 id="mcentre-title">{t("mcentre.title")}</h3>
  <p class="muted">{t("mcentre.help")}</p>
  {#if problem}<p class="problem" role="alert">{problem}</p>{/if}
  <Proposals changed={reload} />
  <form class="row" onsubmit={find}>
    <label class="field" for="mcentre-search">{t("mcentre.search")}</label>
    <input id="mcentre-search" type="search" bind:value={words} />
    <button type="submit" class="button" disabled={busy}>{t("olib.search")}</button>
  </form>
  <label class="check"><input type="checkbox" bind:checked={forgotten} disabled={busy} onchange={load} /> {t("mcentre.show_forgotten")}</label>
  {#if list}
    {#if list.length === 0}<p class="empty">{t("mcentre.none")}</p>{/if}
    <ul class="memories">
      {#each list as memory (memory.id)}
        <li>
          {#if editing === memory.id}
            <form class="row" onsubmit={(event) => { event.preventDefault(); void save(memory); }}>
              <label class="visually-hidden" for={"mcentre-edit-" + memory.id}>{t("mcentre.edit")}</label>
              <input id={"mcentre-edit-" + memory.id} type="text" maxlength="600" bind:value={draft} />
              <button type="submit" class="button" disabled={busy || !draft.trim()}>{t("mcentre.save")}</button>
              <button type="button" class="button quiet" onclick={() => (editing = "")}>{t("chat.cancel")}</button>
            </form>
          {:else}
            <span class="text">{memory.text}</span>
            <span class="muted">{kind(memory.kind)} · {memory.created_at.slice(0, 10)}{#if memory.scope === "project"} · {t("mcentre.project", folderName(memory.project))}{/if}</span>
            <span class="actions">
              {#if memory.status === "active"}
                <button type="button" class="button quiet" disabled={busy} onclick={() => { editing = memory.id; draft = memory.text; }}>{t("mcentre.edit")}</button>
                <button type="button" class="button quiet" disabled={busy} onclick={() => forget(memory)}>{t("mcentre.forget")}</button>
              {:else}
                <button type="button" class="button quiet" disabled={busy} onclick={() => restore(memory, memory.version - 1)}>{t("mcentre.put_back")}</button>
                <button type="button" class="button quiet danger" disabled={busy} onclick={() => (purging = memory.id)}>{t("mcentre.purge")}</button>
              {/if}
              <button type="button" class="button quiet" disabled={busy} aria-expanded={open === memory.id} onclick={() => showHistory(memory)}>{t("mcentre.history")}</button>
            </span>
          {/if}
          {#if purging === memory.id}
            <p class="confirm" role="group" aria-label={t("mcentre.purge")}>
              <span>{t("mcentre.purge_confirm", memory.text)}</span>
              <button type="button" class="button danger" disabled={busy} onclick={() => purge(memory)}>{t("mcentre.purge_yes")}</button>
              <button type="button" class="button" onclick={() => (purging = "")}>{t("chat.cancel")}</button>
            </p>
          {/if}
          {#if open === memory.id}
            <ol class="history">
              {#each history as version (version.version)}
                <li>
                  <span class="muted">{t("mcentre.version", version.version, version.time.replace("T", " "), author(version.author), version.source || "—")}</span>
                  <span>{version.after ? version.after.text : ""}{version.after?.status === "deleted" ? " — " + t("mcentre.forgotten") : ""}</span>
                  {#if version.reason}<span class="muted">{version.reason}</span>{/if}
                  {#if version.version < memory.version && version.after?.status === "active"}
                    <button type="button" class="button quiet" disabled={busy} onclick={() => restore(memory, version.version)}>{t("mcentre.back_to")}</button>
                  {/if}
                </li>
              {/each}
            </ol>
          {/if}
        </li>
      {/each}
    </ul>
  {/if}
  <form class="row" onsubmit={add}>
    <label class="field" for="mcentre-text">{t("mcentre.add")}</label>
    <input id="mcentre-text" type="text" maxlength="600" bind:value={text} />
    <button type="submit" class="button" disabled={busy || !text.trim()}>{t("notes.keep")}</button>
  </form>
  <MemoryDoctor changed={reload} />
  <MemoryTransfer changed={reload} />
  <MessageSearch />
</section>

<style>
  .memory-centre {
    display: flex;
    flex-direction: column;
    gap: var(--space-2);
  }

  h3,
  p {
    margin: 0;
  }

  .muted {
    color: var(--color-text-muted);
    font-size: var(--text-sm);
  }

  .row {
    display: flex;
    flex-wrap: wrap;
    gap: var(--space-2);
    align-items: center;
  }

  .check {
    display: inline-flex;
    gap: var(--space-1);
    align-items: center;
  }

  .memories,
  .history {
    margin: 0;
    padding: 0;
    display: flex;
    flex-direction: column;
    gap: var(--space-2);
  }

  .memories {
    list-style: none;
  }

  .memories > li {
    display: flex;
    flex-wrap: wrap;
    gap: var(--space-2);
    align-items: baseline;
    padding-bottom: var(--space-2);
    border-bottom: 1px solid var(--color-border);
  }

  .memories .text {
    flex: 1 1 20rem;
  }

  .actions {
    display: inline-flex;
    flex-wrap: wrap;
    gap: var(--space-1);
  }

  .history {
    flex-basis: 100%;
    padding-left: var(--space-4);
  }

  .history li {
    display: flex;
    flex-wrap: wrap;
    gap: var(--space-2);
    align-items: baseline;
  }

  .confirm {
    flex-basis: 100%;
    display: flex;
    flex-wrap: wrap;
    gap: var(--space-2);
    align-items: center;
  }
</style>
