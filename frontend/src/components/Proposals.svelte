<script lang="ts">
  // What Lutin learned and waits for the person's validation (A-1, ADR 0024), in Memory › To validate once the data update M-6 is done:
  // accept (changed first if wanted), refuse, and undo an accepted one; and the kinds the person lets Lutin write without asking (setting
  // learning_auto), which stay listed and undoable. Before M-6 the server answers 409: Memory says so. Everything is written by the server.
  // With `skills` (A-3), the same list in the skills block for the curator's archive proposals, with a button that makes it look now.
  import { onMount } from "svelte";
  import { api, ApiError } from "../lib/api";
  import { formatDay } from "../lib/format";
  import { held } from "../lib/held";
  import { language, t, type MessageKey } from "../lib/messages";
  import { may } from "../lib/rights.svelte";
  import { settingsPath } from "../lib/settings";
  import RightsNote from "./RightsNote.svelte";

  let { changed, skills = false }: { changed: () => Promise<void>; skills?: boolean } = $props();

  type Proposal = { id: string; kind: string; text: string; status: string; created_at: string; decided_by: string; draft?: string; target: { scope?: string }; evidence: { conversation?: string } };
  type Answer = { proposals: Proposal[]; waiting: number; automatic: string[] };
  const KINDS = ["fact", "preference", "decision", "lesson"] as const;
  const shown = $derived(skills ? "skill_archive,skill_new,skill_merge" : KINDS.join(","));
  const titleId = $derived(skills ? "proposals-skills-title" : "proposals-title");

  let ready = $state<boolean | null>(null);
  let list = $state<Proposal[]>([]);
  let automatic = $state<string[]>([]);
  let accepted = $state(false);
  let editing = $state("");
  let draft = $state("");
  let busy = $state(false);
  let problem = $state("");

  async function reload(): Promise<void> {
    try {
      const answer = await api<Answer>("GET", `/proposals?kind=${shown}` + (accepted ? "&status=validated" : ""));
      list = answer.proposals;
      automatic = answer.automatic;
      ready = true;
    } catch (cause) {
      if (cause instanceof ApiError && cause.code === "proposals_not_migrated") ready = false;
      else throw cause;
    }
  }

  async function act(action: () => Promise<void>): Promise<void> {
    busy = true;
    problem = "";
    try {
      await action();
      await reload();
    } catch (cause) {
      problem = cause instanceof ApiError && cause.message ? cause.message : t("error.generic", String(cause instanceof ApiError ? cause.code : cause));
    }
    busy = false;
  }

  const decide = (proposal: Proposal, action: "accept" | "refuse" | "undo", body: object = {}): Promise<void> =>
    act(async () => {
      await api("POST", `/proposals/${proposal.id}/${action}`, body);
      editing = "";
      await changed();
    });
  const toggle = (kind: string, on: boolean): Promise<void> =>
    act(async () => {
      const chosen = on ? [...automatic, kind] : automatic.filter((item) => item !== kind);
      await api("PATCH", settingsPath("learning_auto"), { learning_auto: KINDS.filter((item) => chosen.includes(item)) });
    });

  const look = (): Promise<void> =>
    act(async () => {
      await api("POST", "/curator/run", {});
    });

  const kindName = (name: string): string => t(("mcentre.kind." + name) as MessageKey);

  onMount(() => {
    void act(async () => {});
  });
</script>

{#if ready}
  <section class="proposals" aria-labelledby={titleId}>
    <svelte:element this={skills ? "h4" : "h2"} class="heading" id={titleId}>{skills ? t("proposals.skills_title") : t("proposals.title")}</svelte:element>
    <p class="muted">{skills ? t("proposals.skills_help") : t("proposals.help")}</p>
    {#if problem}<p class="problem" role="alert">{problem}</p>{/if}
    <label class="pick"><input type="checkbox" bind:checked={accepted} disabled={busy} onchange={() => act(async () => {})} /> {t("proposals.show_validated")}</label>
    {#if list.length === 0}<p class="muted">{accepted ? t("mcentre.none") : t("proposals.none")}</p>{/if}
    <ul class="items">
      {#each list as proposal (proposal.id)}
        <li>
          {#if editing === proposal.id}
            <form class="row" onsubmit={(event) => { event.preventDefault(); void decide(proposal, "accept", { text: draft }); }}>
              <label class="visually-hidden" for={"proposal-edit-" + proposal.id}>{t("mcentre.edit")}</label>
              <input id={"proposal-edit-" + proposal.id} type="text" maxlength="600" bind:value={draft} />
              <button type="submit" class="button" disabled={busy || !draft.trim()}>{t("proposals.accept_edited")}</button>
              <button type="button" class="button quiet" onclick={() => (editing = "")}>{t("chat.cancel")}</button>
            </form>
          {:else}
            <span class="text">{proposal.text}</span>
            {#if proposal.draft}
              <details class="draft"><summary>{t("proposals.read_draft")}</summary><pre>{proposal.draft}</pre></details>
            {/if}
            <span class="muted">{kindName(proposal.kind)} · {formatDay(proposal.created_at, language())}{proposal.decided_by === "auto" ? " · " + t("proposals.by_auto") : ""}{#if !skills}{" "}· {t(proposal.target.scope === "project" ? "proposals.for_project" : "proposals.for_me")}{#if /^[0-9a-f]{8}$/.test(proposal.evidence.conversation ?? "")}{" "}· <a href={"#/chat/" + proposal.evidence.conversation}>{t("proposals.from")}</a>{/if}{/if}</span>
            <span class="actions">
              {#if proposal.status === "proposed"}
                <button type="button" class="button" disabled={busy} onclick={() => decide(proposal, "accept")}>{t("proposals.accept")}</button>
                {#if !skills}
                  <button type="button" class="button quiet" disabled={busy} onclick={() => { editing = proposal.id; draft = proposal.text; }}>{t("mcentre.edit")}</button>
                {/if}
                <button type="button" class="button quiet" disabled={busy} onclick={() => decide(proposal, "refuse")}>{t("proposals.refuse")}</button>
              {:else if proposal.status === "validated"}
                <button type="button" class="button quiet" disabled={busy} onclick={() => decide(proposal, "undo")}>{t("proposals.undo")}</button>
              {/if}
            </span>
          {/if}
        </li>
      {/each}
    </ul>
    {#if skills}
      <p class="row"><button type="button" class="button quiet curator" disabled={busy || !may()} onclick={look}>{t("proposals.curator_now")}</button></p>
    {:else}
      <fieldset class="auto">
        <legend>{t("proposals.auto")}</legend>
        {#each KINDS as kind (kind)}
          <label class="pick"><input type="checkbox" checked={automatic.includes(kind)} use:held={{ value: automatic.includes(kind), busy }} disabled={busy || !may()} onchange={(event) => toggle(kind, event.currentTarget.checked)} /> {kindName(kind)}</label>
        {/each}
        <p class="muted">{t("proposals.auto_help")}</p>
        <RightsNote />
      </fieldset>
    {/if}
  </section>
{:else if ready === false && !skills}
  <p class="empty">{t("proposals.later")}</p>
{/if}

<style>
  .proposals {
    display: flex;
    flex-direction: column;
    gap: var(--space-2);
    padding: var(--space-3);
    border: 1px solid var(--color-border);
    border-radius: var(--radius-md);
  }

  .heading,
  p {
    margin: 0;
  }

  h2.heading {
    font-size: var(--text-lg);
  }

  .muted {
    color: var(--color-text-muted);
    font-size: var(--text-sm);
  }

  .row,
  .auto {
    display: flex;
    flex-wrap: wrap;
    gap: var(--space-2);
    align-items: center;
  }

  .auto {
    margin: 0;
    border: 0;
    padding: 0;
  }

  .auto legend {
    padding: 0;
    margin-right: var(--space-2);
    float: left;
  }

  .auto p {
    flex-basis: 100%;
  }

  .pick {
    display: inline-flex;
    gap: var(--space-1);
    align-items: center;
  }

  .items {
    margin: 0;
    padding: 0;
    list-style: none;
    display: flex;
    flex-direction: column;
    gap: var(--space-2);
  }

  .items > li {
    display: flex;
    flex-wrap: wrap;
    gap: var(--space-2);
    align-items: baseline;
    padding-bottom: var(--space-2);
    border-bottom: 1px solid var(--color-border);
  }

  .items .text {
    flex: 1 1 20rem;
  }

  .actions {
    display: inline-flex;
    flex-wrap: wrap;
    gap: var(--space-1);
  }
</style>
