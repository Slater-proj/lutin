<script lang="ts">
  // The plan of the progress sheet as a structure (V2 RUNTIME-006), in the conversation: the goal, the constraints, the budgets, and the steps,
  // criteria and deliverables with their marks. It is drawn only when the sheet holds a plan, folded up so that a conversation without one is not
  // crowded. A session with the configurator right ticks a line (POST .../plan/check) or edits the parts (PUT .../plan/structure); another only
  // reads. « Everything is ticked » says what was ticked, never that the work was checked. Read again when `tick` moves (the end of each turn).
  import { api } from "../lib/api";
  import { t, type MessageKey } from "../lib/messages";
  import { explainError } from "../lib/session_rights";
  import { changedParts, CHECKABLE, draftsOf, hasPlan, LIMITS, PARTS, ticked, tooLong, type Checkable, type Drafts, type Item, type ItemState, type Structure } from "../lib/structured_plan";

  let { conversation, tick, canConfigure }: { conversation: string; tick: number; canConfigure: boolean } = $props();

  let structure = $state<Structure | null>(null);
  let editing = $state(false);
  let drafts = $state<Drafts | null>(null);
  let busy = $state(false);
  let problem = $state("");
  let notice = $state("");

  const base = $derived("/conversations/" + encodeURIComponent(conversation) + "/plan");
  const long = $derived(drafts ? tooLong(drafts) : null);
  const changes = $derived(structure && drafts ? changedParts(structure, drafts) : {});

  let sequence = 0;
  async function load(id: string): Promise<void> {
    const mine = ++sequence;
    const answer = await api<{ structure?: Structure }>("GET", "/conversations/" + encodeURIComponent(id) + "/plan").catch(() => null);
    if (mine === sequence && !editing) structure = answer?.structure ?? null;
  }

  $effect(() => {
    void tick;
    void load(conversation); // while it is being edited, what was typed stays (the Chat draws one card per conversation)
  });

  async function act(action: () => Promise<void>): Promise<void> {
    if (busy) return;
    busy = true;
    problem = "";
    notice = "";
    try {
      await action();
    } catch (cause) {
      problem = explainError(cause);
    }
    busy = false;
  }

  const check = (section: Checkable, item: Item, state: ItemState): Promise<void> =>
    act(async () => {
      structure = (await api<{ structure: Structure }>("POST", base + "/check", { section, item: item.index, state })).structure;
    });

  function startEditing(): void {
    if (!structure) return;
    drafts = draftsOf(structure);
    editing = true;
  }

  function leaveEditing(): void {
    editing = false;
    void load(conversation); // an answer may have changed it meanwhile
  }

  const save = (): Promise<void> =>
    act(async () => {
      structure = (await api<{ structure: Structure }>("PUT", base + "/structure", changes)).structure;
      editing = false;
      notice = t("splan.saved");
    });

  const progressOf = (section: Checkable): string => (structure ? `${structure.progress[section].done}/${structure.progress[section].total}` : "");
  const listed = $derived(structure ? ([["constraints", structure.constraints], ["budgets", structure.budgets]] as const) : []);
</script>

{#if hasPlan(structure)}
  <details class="splan">
    <summary>
      <span class="title">{t("splan.title")}</span>
      <span class="muted">{t("splan.progress", progressOf("steps"))}</span>
      {#if structure.all_checked}<span class="tag">{t("splan.all_ticked")}</span>{/if}
    </summary>
    {#if editing && drafts}
      <form
        class="edit"
        onsubmit={(event) => {
          event.preventDefault();
          void save();
        }}
      >
        {#each PARTS as part (part)}
          <label>
            <span>{t(("splan.part." + part) as MessageKey)} <span class="muted">({t("splan.limit", LIMITS[part])})</span></span>
            <textarea rows={part === "goal" ? 2 : 4} bind:value={drafts[part]}></textarea>
          </label>
        {/each}
        {#if long}<p class="problem" role="alert">{t("splan.too_many", t(("splan.part." + long) as MessageKey), LIMITS[long])}</p>{/if}
        <div class="line">
          <button type="submit" class="button primary" disabled={busy || long !== null || Object.keys(changes).length === 0}>{t("splan.save")}</button>
          <button type="button" class="button" disabled={busy} onclick={leaveEditing}>{t("chat.cancel")}</button>
        </div>
      </form>
    {:else}
      {#if structure.goal}<p><strong>{t("splan.part.goal")}</strong> {structure.goal}</p>{/if}
      {#if structure.current_step}<p><strong>{t("splan.current")}</strong> {structure.current_step}</p>{/if}
      {#each listed as [part, lines] (part)}
        {#if lines.length}
          <h3>{t(("splan.part." + part) as MessageKey)}</h3>
          <ul>
            {#each lines as line, index (index)}<li>{line}</li>{/each}
          </ul>
        {/if}
      {/each}
      {#each CHECKABLE as section (section)}
        {#if structure[section].length}
          <h3>{t(("splan.part." + section) as MessageKey)} <span class="muted">{progressOf(section)}</span></h3>
          <ul class="items" aria-label={t(("splan.part." + section) as MessageKey)}>
            {#each structure[section] as item (item.index)}
              <li class:dropped={item.state === "dropped"}>
                {#if canConfigure}
                  <label class="row">
                    <input type="checkbox" checked={item.state === "done"} disabled={busy || item.state === "dropped"} onchange={() => check(section, item, ticked(item.state))} />
                    <span>{item.text}</span>
                  </label>
                {:else}
                  <span class="row">{item.text}</span>
                {/if}
                <span class={"tag " + item.state}>{t(("splan.state." + item.state) as MessageKey)}</span>
                {#if canConfigure && (item.state === "dropped" || item.state === "todo")}
                  <button type="button" class="button quiet" disabled={busy} onclick={() => check(section, item, item.state === "dropped" ? "todo" : "dropped")}
                    >{item.state === "dropped" ? t("splan.restore") : t("splan.drop")}<span class="visually-hidden"> : {item.text}</span></button
                  >
                {/if}
              </li>
            {/each}
          </ul>
        {/if}
      {/each}
      {#if structure.all_checked}<p class="muted">{t("splan.all_ticked_help")}</p>{/if}
      {#if canConfigure}
        <div class="line"><button type="button" class="button" disabled={busy} onclick={startEditing}>{t("splan.edit")}</button></div>
      {/if}
    {/if}
    {#if notice}<p class="muted" role="status">{notice}</p>{/if}
    {#if problem}<p class="problem" role="alert">{problem}</p>{/if}
  </details>
{/if}

<style>
  .splan {
    position: relative;
    padding: var(--space-3);
    border: 1px solid var(--color-border);
    border-radius: var(--radius-md);
    background: var(--color-surface);
    max-height: 40vh;
    overflow-y: auto;
  }

  summary {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: var(--space-2);
    min-height: var(--target);
    cursor: pointer;
  }

  .title {
    font-weight: 600;
  }

  h3 {
    margin: var(--space-3) 0 var(--space-1);
    font-size: var(--text-md);
  }

  p {
    margin: var(--space-2) 0 0;
  }

  ul {
    margin: 0;
    padding-left: var(--space-5);
  }

  .items {
    padding-left: 0;
    list-style: none;
    display: flex;
    flex-direction: column;
    gap: var(--space-1);
  }

  .items li {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: var(--space-2);
  }

  .row {
    display: inline-flex;
    align-items: center;
    gap: var(--space-2);
    min-height: var(--target);
  }

  .dropped .row {
    text-decoration: line-through;
  }

  .tag {
    padding: 0 var(--space-2);
    border: 1px solid var(--color-border-strong);
    border-radius: var(--radius-pill);
    font-size: var(--text-xs);
    font-weight: 600;
  }

  .tag.done {
    background: var(--color-accent-soft);
  }

  .edit {
    display: flex;
    flex-direction: column;
    gap: var(--space-2);
    margin-top: var(--space-2);
    font-size: var(--text-sm);
  }

  .edit label {
    display: flex;
    flex-direction: column;
    gap: var(--space-1);
    font-weight: 600;
  }

  textarea {
    font: inherit;
    width: 100%;
    resize: vertical;
  }

  .line {
    display: flex;
    flex-wrap: wrap;
    gap: var(--space-2);
    margin-top: var(--space-2);
  }

  .muted {
    color: var(--color-text-muted);
    font-size: var(--text-sm);
    font-weight: 400;
  }

  .problem {
    color: var(--color-danger);
  }
</style>
