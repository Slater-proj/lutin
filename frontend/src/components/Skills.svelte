<script lang="ts">
  // The skills: sheets of your own saying how you want something done. The model sees only the title and the « read when… » line of each, and opens a sheet when it needs it.
  // Adding, changing and deleting need the configurator right (this machine or its declared administrator): see RightsNote.
  // V2 A-2: each change is a version that can be put back, and a skill can be locked so that the model never changes it.
  import { formatMoment } from "../lib/format";
  import { onMount } from "svelte";
  import { api, ApiError } from "../lib/api";
  import { held } from "../lib/held";
  import { language, t } from "../lib/messages";
  import { may } from "../lib/rights.svelte";
  import Learning from "./Learning.svelte";
  import Proposals from "./Proposals.svelte";
  import RightsNote from "./RightsNote.svelte";
  import EmptyGuide from "./EmptyGuide.svelte";
  import NewForm from "./NewForm.svelte";

  type Skill = { name: string; title: string; read_when: string; locked: boolean; hidden: number };
  type Version = { version: number; text: string; author: string; source: string; time: string };
  type Gone = { name: string; deleted: string; version: number };

  let skills = $state<Skill[] | null>(null);
  let gone = $state<Gone[]>([]);
  let problem = $state("");
  let making = $state(false); // the form is open
  let busy = $state(false);
  let deleting = $state("");
  // The sheet being changed (empty: a new one is being written). A new sheet needs a name; a name cannot be changed afterwards.
  let editing = $state("");
  let name = $state("");
  let text = $state("");
  // words that filter the list (title or file name)
  let filter = $state("");
  const visible = $derived(
    (skills ?? []).filter((skill) => !filter.trim() || (skill.title + " " + skill.name).toLowerCase().includes(filter.trim().toLowerCase())),
  );
  // the skill whose versions are shown
  let open = $state("");
  let versions = $state<Version[]>([]);

  function explain(cause: unknown): string {
    if (cause instanceof ApiError) {
      if (cause.code === "configurator") return t("skills.only_here");
      return cause.message || (cause.code === "unreachable" ? t("error.unreachable") : t("error.generic", cause.code));
    }
    return t("error.generic", String(cause));
  }

  async function act(action: () => Promise<void>): Promise<void> {
    if (busy) return;
    busy = true;
    try {
      problem = "";
      await action();
    } catch (cause) {
      problem = explain(cause);
    }
    busy = false;
  }

  const sheet = (skill: string): string => `/skills/${encodeURIComponent(skill)}`;

  function reset(): void {
    editing = "";
    name = "";
    text = "";
  }

  // the archive and history below are drawn again each time the list is read (an archive accepted or undone changes both)
  let readings = $state(0);
  // after every change: the list, the skills that can come back, and the archive and history below
  async function relist(): Promise<void> {
    // both at once, shown together: with the list alone, the form is on screen while what is sent from it is still refused
    const [list, deleted] = await Promise.all([
      api<{ skills: Skill[] }>("GET", "/skills"),
      api<{ skills: Gone[] }>("GET", "/deleted-skills").catch(() => ({ skills: [] as Gone[] })),
    ]);
    skills = list.skills;
    gone = deleted.skills;
    readings += 1;
  }
  const load = (): Promise<void> => act(relist);

  const edit = (skill: Skill): Promise<void> =>
    act(async () => {
      text = (await api<{ text: string }>("GET", sheet(skill.name))).text;
      editing = skill.name;
      name = skill.name;
    });

  const save = (event: SubmitEvent): Promise<void> => {
    event.preventDefault();
    return act(async () => {
      if (editing) await api("PATCH", sheet(editing), { text });
      else await api("POST", "/skills", { name: name.trim(), text });
      await relist();
      reset();
    });
  };

  const remove = (skill: Skill): Promise<void> =>
    act(async () => {
      await api("DELETE", sheet(skill.name));
      deleting = "";
      if (open === skill.name) open = "";
      if (editing === skill.name) reset();
      await relist();
    });

  const showVersions = (skill: Skill): Promise<void> =>
    act(async () => {
      if (open === skill.name) {
        open = "";
        return;
      }
      versions = (await api<{ versions: Version[] }>("GET", sheet(skill.name) + "/versions")).versions;
      open = skill.name;
    });

  const restore = (skill: Skill, version: number): Promise<void> =>
    act(async () => {
      await api("POST", sheet(skill.name) + "/restore", { version });
      versions = (await api<{ versions: Version[] }>("GET", sheet(skill.name) + "/versions")).versions;
      await relist();
    });

  const bringBack = (skill: Gone): Promise<void> =>
    act(async () => {
      await api("POST", sheet(skill.name) + "/restore", { version: skill.version });
      await relist();
    });

  const lock = (skill: Skill, locked: boolean): Promise<void> =>
    act(async () => {
      await api("POST", sheet(skill.name) + "/lock", { locked });
      await relist();
    });

  const author = (name: string): string => (name === "model" ? t("mcentre.by.model") : name === "file" ? t("skills.by_file") : t("mcentre.by.user"));

  onMount(() => {
    void load();
  });
</script>

<section class="skills" aria-labelledby="skills-title">
  <h2 id="skills-title">{t("skills.title")}</h2>
  <p class="muted">{t("skills.intro")}</p>
  <RightsNote />
  {#if problem}<p class="problem" role="alert">{problem}</p>{/if}
  <Proposals skills changed={load} />

  {#if skills}
    {#if skills.length === 0}
      {#if !making && !editing}<EmptyGuide icon="extensions" text={t("skills.none")} mark="skills-empty" action={may() ? t("skills.add_title") : ""} onaction={() => (making = true)} />{/if}
    {:else}
      {#if skills.length > 5}
        <label class="filter"><span>{t("skills.filter")}</span> <input id="skills-filter" type="search" bind:value={filter} /></label>
      {/if}
      <ul class="list" aria-label={t("skills.title")}>
        {#each visible as skill (skill.name)}
          <li class="item">
            <div class="line">
              <strong>{skill.title}</strong>
              <span class="muted">{skill.name}</span>
            </div>
            {#if skill.read_when}<p class="muted">{t("skills.read_when", skill.read_when)}</p>{/if}
            {#if skill.hidden}<p class="problem hidden-chars">{t("skills.hidden", skill.hidden)}</p>{/if}
            <div class="actions">
              <button type="button" class="button" disabled={busy || !may()} onclick={() => edit(skill)}>{t("skills.edit")}</button>
              {#if deleting === skill.name}
                <span class="confirm" role="group" aria-label={t("skills.delete_confirm", skill.name)}>
                  <span>{t("skills.delete_confirm", skill.name)}</span>
                  <button type="button" class="button danger" disabled={busy} onclick={() => remove(skill)}>{t("skills.delete_yes")}</button>
                  <button type="button" class="button" onclick={() => (deleting = "")}>{t("chat.cancel")}</button>
                </span>
              {:else}
                <button type="button" class="button" disabled={busy || !may()} onclick={() => (deleting = skill.name)}>{t("skills.delete")}</button>
              {/if}
              <button type="button" class="button quiet" disabled={busy} aria-expanded={open === skill.name} onclick={() => showVersions(skill)}>{t("skills.versions")}</button>
              <label class="lock"><input type="checkbox" checked={skill.locked} use:held={{ value: skill.locked, busy }} disabled={busy || !may()} onchange={(event) => lock(skill, event.currentTarget.checked)} /> {t("skills.locked")}</label>
            </div>
            {#if open === skill.name}
              <ol class="versions">
                {#each versions as version, index (version.version)}
                  <li>
                    <span class="muted">{t("mcentre.version", version.version, formatMoment(version.time, language()), author(version.author), version.source || "—")}</span>
                    {#if !version.text}<span class="muted">{t("skills.deleted")}</span>{/if}
                    {#if index > 0 && version.text}
                      <button type="button" class="button quiet" disabled={busy || !may()} onclick={() => restore(skill, version.version)}>{t("mcentre.back_to")}</button>
                    {/if}
                  </li>
                {/each}
              </ol>
            {/if}
          </li>
        {/each}
      </ul>
    {/if}

    {#if gone.length > 0}
      <details class="gone">
        <summary>{t("skills.gone_title", gone.length)}</summary>
        <ul class="list" aria-label={t("skills.gone_title", gone.length)}>
          {#each gone as skill (skill.name)}
            <li class="line">
              <span>{skill.name}</span>
              <span class="muted">{t("skills.gone_when", formatMoment(skill.deleted, language()))}</span>
              <button type="button" class="button quiet" disabled={busy || !may()} onclick={() => bringBack(skill)}>{t("skills.bring_back")}</button>
            </li>
          {/each}
        </ul>
      </details>
    {/if}

    {#if may()}
    <NewForm title={editing ? t("skills.edit_title", editing) : t("skills.add_title")} empty={skills.length === 0} forceOpen={!!editing} bind:opened={making}>
    <form class="add" onsubmit={save}>
      <h3>{editing ? t("skills.edit_title", editing) : t("skills.add_title")}</h3>
      {#if !editing}
        <label for="skill-name">{t("skills.name")}</label>
        <input id="skill-name" type="text" bind:value={name} maxlength="99" autocomplete="off" spellcheck="false" placeholder="my-notes.md" aria-describedby="skill-name-help" required />
        <p class="muted" id="skill-name-help">{t("skills.name_help")}</p>
      {/if}
      <label for="skill-text">{t("skills.text")}</label>
      <textarea id="skill-text" rows="8" maxlength="60000" bind:value={text} aria-describedby="skill-text-help"></textarea>
      <p class="muted" id="skill-text-help">{t("skills.text_help")}</p>
      <div class="actions">
        <button type="submit" class="button primary" disabled={busy || !text.trim() || (!editing && !name.trim())}>{editing ? t("skills.save") : t("skills.add")}</button>
        {#if editing}<button type="button" class="button" onclick={reset}>{t("chat.cancel")}</button>{/if}
      </div>
    </form>
    </NewForm>
    {/if}
  {:else if !problem}
    <p class="muted">{t("skills.loading")}</p>
  {/if}
  {#key readings}<Learning changed={load} />{/key}
</section>

<style>
  .skills {
    display: flex;
    flex-direction: column;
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

  .list {
    display: flex;
    flex-direction: column;
    gap: var(--space-2);
    margin: 0;
    padding: 0;
    list-style: none;
  }

  .item,
  .add {
    display: flex;
    flex-direction: column;
    gap: var(--space-2);
    padding: var(--space-4);
    border: 1px solid var(--color-border);
    border-radius: var(--radius-lg);
    background: var(--color-surface);
  }

  .line,
  .actions {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: var(--space-2);
  }


  label {
    font-weight: 600;
  }

  input[type="text"],
  textarea {
    max-width: 40rem;
    min-height: var(--target);
    padding: var(--space-2) var(--space-3);
    border: 1px solid var(--color-border-strong);
    border-radius: var(--radius-md);
    background: var(--color-bg);
    color: var(--color-text);
    font: inherit;
  }

  .danger {
    background: var(--color-danger-soft);
    color: var(--color-danger);
  }

  .problem {
    color: var(--color-danger);
    font-size: var(--text-sm);
  }

  .lock {
    display: inline-flex;
    gap: var(--space-1);
    align-items: center;
  }

  .versions {
    margin: 0;
    padding-left: var(--space-4);
    display: flex;
    flex-direction: column;
    gap: var(--space-1);
  }

  .versions li {
    display: flex;
    flex-wrap: wrap;
    gap: var(--space-2);
    align-items: baseline;
  }
</style>
