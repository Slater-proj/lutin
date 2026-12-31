<script lang="ts">
  // Under the skills (V2 A-4, UI-003): the skills the curator archived, each one put back in one click, and the learning timeline: what Lutin
  // learned and what changed in its skills, the newest first. Before the data update M-6 the timeline answers 409 and only the archive shows.
  import { formatMoment } from "../lib/format";
  import { onMount } from "svelte";
  import { api, ApiError } from "../lib/api";
  import { language, t, type MessageKey } from "../lib/messages";
  import { may } from "../lib/rights.svelte";

  let { changed }: { changed: () => Promise<void> } = $props();

  type Archived = { name: string; title: string };
  type Event = {
    time: string;
    type: "proposal" | "skill_version";
    kind?: string;
    text?: string;
    status?: string;
    by: string;
    skill?: string;
    version?: number;
    source?: string;
    deleted?: boolean;
  };

  let archived = $state<Archived[]>([]);
  let events = $state<Event[] | null>(null);
  let busy = $state(false);
  let problem = $state("");

  const explain = (cause: unknown): string => (cause instanceof ApiError && cause.message ? cause.message : t("error.generic", String(cause instanceof ApiError ? cause.code : cause)));

  let asked = 0; // the last reading asked: the answer to an earlier one is dropped
  async function reload(): Promise<void> {
    const mine = ++asked;
    const { skills } = await api<{ skills: Archived[] }>("GET", "/skill-archive");
    if (mine !== asked) return;
    archived = skills;
    const read = await api<{ events: Event[] }>("GET", "/learning/timeline?limit=50").then(
      (answer) => answer.events,
      (cause) => {
        if (cause instanceof ApiError && cause.code === "proposals_not_migrated") return null;
        throw cause;
      },
    );
    if (mine === asked) events = read;
  }

  async function act(action: () => Promise<void>): Promise<void> {
    busy = true;
    problem = "";
    try {
      await action();
      await reload();
    } catch (cause) {
      problem = explain(cause);
    }
    busy = false;
  }

  const putBack = (skill: Archived): Promise<void> =>
    act(async () => {
      await api("POST", `/skill-archive/${encodeURIComponent(skill.name)}/restore`, {});
      await changed();
    });

  const who = (name: string): string => (name === "auto" ? t("proposals.by_auto") : name === "model" ? t("mcentre.by.model") : name === "file" ? t("skills.by_file") : t("mcentre.by.user"));
  const line = (event: Event): string =>
    event.type === "proposal"
      ? `${t(("mcentre.kind." + event.kind) as MessageKey)} · ${t(("learning.status." + event.status) as MessageKey)} · ${event.text}`
      : `${event.skill} · v${event.version} · ${who(event.by)}${event.deleted ? " · " + t("skills.deleted") : ""}`;

  onMount(() => {
    // not one of the actions that disable the buttons: the archive is shown before the timeline is read, and can be used at once
    void reload().catch((cause) => (problem = explain(cause)));
  });
</script>

<section class="learning" aria-labelledby="learning-title">
  <h3 id="learning-title">{t("learning.title")}</h3>
  {#if problem}<p class="problem" role="alert">{problem}</p>{/if}
  <h4>{t("learning.archive")}</h4>
  {#if archived.length === 0}
    <p class="muted">{t("learning.archive_none")}</p>
  {:else}
    <ul class="archive">
      {#each archived as skill (skill.name)}
        <li>
          <span><strong>{skill.title}</strong> <span class="muted">{skill.name}</span></span>
          <button type="button" class="button quiet" disabled={busy || !may()} onclick={() => putBack(skill)}>{t("learning.put_back")}</button>
        </li>
      {/each}
    </ul>
  {/if}
  {#if events}
    <details class="timeline">
      <summary>{t("learning.timeline", events.length)}</summary>
      {#if events.length === 0}<p class="muted">{t("learning.timeline_none")}</p>{/if}
      <ol>
        {#each events as event, index (index)}
          <li><span class="muted">{formatMoment(event.time, language())}</span> <span>{line(event)}</span></li>
        {/each}
      </ol>
    </details>
  {/if}
</section>

<style>
  .learning {
    display: flex;
    flex-direction: column;
    gap: var(--space-2);
  }

  h3,
  h4,
  p {
    margin: 0;
  }

  .muted {
    color: var(--color-text-muted);
    font-size: var(--text-sm);
  }

  .archive,
  .timeline ol {
    margin: 0;
    padding: 0;
    list-style: none;
    display: flex;
    flex-direction: column;
    gap: var(--space-1);
  }

  .archive li {
    display: flex;
    flex-wrap: wrap;
    gap: var(--space-2);
    align-items: baseline;
    justify-content: space-between;
  }

  .timeline ol {
    margin-top: var(--space-2);
  }
</style>
