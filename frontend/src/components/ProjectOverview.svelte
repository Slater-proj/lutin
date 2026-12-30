<script lang="ts">
  // The first part of a project's page: its figures, each a way to its part; its instructions; its last conversations; what Lutin found in the folder, and
  // another assistant's data to take over. Everything is read from the project itself, whether it is the one in use or not.
  import { api, ApiError } from "../lib/api";
  import { formatDay } from "../lib/format";
  import { language, t } from "../lib/messages";
  import { addressOf } from "../lib/projects_page";
  import type { ConversationSummary, Project } from "../lib/types";
  import Icon, { type IconName } from "./Icon.svelte";
  import Takeover from "./Takeover.svelte";

  type Preview = {
    error: string;
    files: number;
    truncated: boolean;
    reads: string[];
    conversation_copies: number;
    git: boolean;
    previous_assistant: { conversations: number; memory: string[]; skills: number; folder: string; to_take_over: boolean } | null;
  };

  let { project, canConfigure }: { project: Project; canConfigure: boolean } = $props();
  const id = $derived(project.id);
  const url = $derived(`/projects/${encodeURIComponent(project.id)}`);

  let preview = $state<Preview | null>(null);
  let recent = $state<ConversationSummary[] | null>(null);
  let decisions = $state<number | null>(null);
  let skills = $state<number | null>(null);
  let taken = $state<string[]>([]); // the report of a takeover: kept here, the takeover block goes once nothing is left to take
  let problem = $state("");

  const look = (): Promise<void> =>
    api<Preview>("GET", url + "/preview").then(
      (answer) => void (preview = answer),
      (cause) => void (problem = cause instanceof ApiError && cause.message ? cause.message : t("error.generic", String(cause))),
    );

  $effect(() => {
    void look();
    // each figure comes when it is known; one that cannot be read is left out, the others stay
    api<{ conversations: ConversationSummary[] }>("GET", "/conversations?project=" + encodeURIComponent(id)).then((answer) => void (recent = answer.conversations.slice(0, 5)), () => undefined);
    api<{ decisions: unknown[] }>("GET", url + "/decisions?replaced=0").then((answer) => void (decisions = answer.decisions.length), () => undefined);
    api<{ skills: { on: boolean }[] }>("GET", url + "/tools").then((answer) => void (skills = answer.skills.filter((skill) => skill.on).length), () => undefined);
  });

  type Figure = { id: string; icon: IconName; value: string; label: string; href?: string };
  const figures = $derived<Figure[]>([
    { id: "conversations", icon: "chat", value: String(project.conversations), label: t(project.conversations === 1 ? "poverview.conversations_one" : "poverview.conversations"), href: addressOf(id, "conversations") },
    ...(preview && !preview.error ? [{ id: "files", icon: "file" as const, value: preview.files + (preview.truncated ? "+" : ""), label: t(preview.files === 1 ? "poverview.files_one" : "poverview.files"), href: addressOf(id, "files") }] : []),
    ...(decisions === null ? [] : [{ id: "decisions", icon: "decision" as const, value: String(decisions), label: t(decisions === 1 ? "poverview.decisions_one" : "poverview.decisions"), href: addressOf(id, "decisions") }]),
    ...(skills === null ? [] : [{ id: "skills", icon: "skill" as const, value: String(skills), label: t(skills === 1 ? "poverview.skills_one" : "poverview.skills"), href: addressOf(id, "tools") }]),
  ]);
</script>

{#snippet figure(item: Figure)}
  <span class={"mark " + item.id}><Icon name={item.icon} size={18} /></span><strong>{item.value}</strong><span class="muted">{item.label}</span>
{/snippet}

<div class="overview">
  {#if problem}<p class="problem" role="alert">{problem}</p>{/if}
  <ul class="figures" aria-label={t("poverview.figures")}>
    {#each figures as item (item.id)}
      <li>{#if item.href}<a class="figure" href={item.href}>{@render figure(item)}</a>{:else}<div class="figure">{@render figure(item)}</div>{/if}</li>
    {/each}
  </ul>

  <div class="sides">
    <div class="column">
      <section aria-labelledby="poverview-recent">
        <h3 id="poverview-recent">{t("poverview.recent")}</h3>
        {#if recent?.length}
          <ul class="recent">
            {#each recent as conversation (conversation.id)}
              <li><a href={"#/chat/" + conversation.id}><span class="title">{conversation.title || t("chat.untitled")}</span><span class="muted">{formatDay(conversation.updated_at, language())}</span></a></li>
            {/each}
          </ul>
          <div><a class="button quiet" href={addressOf(id, "conversations")}>{t("poverview.all_conversations")}</a></div>
        {:else if recent}
          <p class="empty">{t("poverview.no_conversation")}</p>
        {/if}
      </section>

      <section aria-labelledby="poverview-found">
        <h3 id="poverview-found">{t("poverview.found")}</h3>
        {#if taken.length}<ul class="taken" role="status">{#each taken as line, index (index)}<li>{line}</li>{/each}</ul>{/if}
        {#if preview?.error}
          <p class="problem">{preview.error}</p>
        {:else if preview}
          <ul class="facts">
            <li><a href={addressOf(id, "files")}>{preview.files === 1 ? t("projects.files_one") : t(preview.truncated ? "projects.files_many" : "projects.files", preview.files)}</a></li>
            {#each preview.reads as read (read)}<li>{t("projects.reads", read)}</li>{/each}
            {#if preview.conversation_copies}<li>{t("projects.copies", preview.conversation_copies)}</li>{/if}
            {#if preview.git}<li>{t("projects.git")}</li>{/if}
          </ul>
          {#if preview.previous_assistant?.to_take_over && canConfigure}
            <p>{t("projects.previous", preview.previous_assistant.conversations, preview.previous_assistant.skills)}</p>
            <Takeover path={preview.previous_assistant.folder} ondone={(summary) => ((taken = summary), void look())} />
          {:else if preview.previous_assistant}
            <p class="muted">{t("projects.previous_done")}</p>
          {/if}
        {:else if !problem}
          <p class="muted" role="status">{t("projects.reading")}</p>
        {/if}
      </section>
    </div>

    <section aria-labelledby="poverview-instructions">
      <h3 id="poverview-instructions">{t("psettings.instructions")}</h3>
      {#if project.instructions}<p class="instructions">{project.instructions}</p>{:else}<p class="muted">{t("poverview.no_instructions")}</p>{/if}
      {#if project.agents_md}<p class="muted">{t("psettings.agents_md")}</p>{/if}
      <div><a class="button quiet" href={addressOf(id, "instructions")}>{t(project.instructions ? "poverview.change_instructions" : "poverview.write_instructions")}</a></div>
    </section>
  </div>
</div>

<style>
  .overview,
  section {
    display: flex;
    flex-direction: column;
    gap: var(--space-3);
  }

  .overview {
    gap: var(--space-4);
  }

  .figures {
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(9rem, 1fr));
    gap: var(--space-3);
    margin: 0;
    padding: 0;
    list-style: none;
  }

  .figure {
    display: grid;
    grid-template-columns: auto 1fr;
    align-items: center;
    column-gap: var(--space-2);
    height: 100%;
    padding: var(--space-3) var(--space-4);
    border: 1px solid var(--color-border);
    border-radius: var(--radius-lg);
    background: var(--color-surface);
    color: var(--color-text);
    text-decoration: none;
  }

  a.figure:hover {
    border-color: var(--color-accent);
  }

  .figure strong {
    font-size: var(--text-xl);
    font-variant-numeric: tabular-nums;
    line-height: var(--line-tight);
  }

  .figure .muted {
    grid-column: 1 / -1;
  }

  .mark {
    display: inline-flex;
  }

  .mark.conversations {
    color: var(--color-conversation);
  }

  .mark.files {
    color: var(--color-file);
  }

  .mark.decisions {
    color: var(--color-decision);
  }

  .mark.skills {
    color: var(--color-agent);
  }

  .sides {
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(min(100%, 22rem), 1fr));
    align-items: start;
    gap: var(--space-4);
  }

  .column {
    display: grid; /* one under the other, whatever the height of what stands beside */
    gap: var(--space-4);
    min-width: 0;
  }

  section {
    padding: var(--space-4);
    border: 1px solid var(--color-border);
    border-radius: var(--radius-lg);
    background: var(--color-surface);
  }

  h3 {
    margin: 0;
    font-size: var(--text-md);
  }

  p {
    margin: 0;
  }

  .muted {
    color: var(--color-text-muted);
    font-size: var(--text-sm);
  }

  .recent {
    margin: 0;
    padding: 0;
    list-style: none;
  }

  .recent a {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: var(--space-3);
    min-height: var(--target);
    border-top: 1px solid var(--color-border);
    color: var(--color-text);
    text-decoration: none;
  }

  .recent a:hover .title {
    text-decoration: underline;
  }

  .title {
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }

  .recent .muted {
    flex: none;
  }

  .instructions {
    max-height: 9rem;
    overflow: auto;
    padding-left: var(--space-3);
    border-left: 3px solid var(--color-accent);
    overflow-wrap: anywhere;
    white-space: pre-wrap;
  }

  .facts,
  .taken {
    margin: 0;
    padding-left: var(--space-4);
    font-size: var(--text-sm);
  }

  .problem {
    padding: var(--space-2) var(--space-3);
    border: 1px solid var(--color-danger);
    border-radius: var(--radius-md);
    background: var(--color-danger-soft);
  }
</style>
