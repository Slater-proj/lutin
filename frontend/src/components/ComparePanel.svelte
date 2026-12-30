<script lang="ts">
  // One changed file, what it was beside what it is, in a panel over the right of the window: the changed part of each line is marked, and the file is kept or put
  // back from here, then the next one opens. On a narrow panel the two sides follow each other (components/Diff.svelte).
  import { t } from "../lib/messages";
  import { pairs, type Side } from "../lib/diff_pairs";
  import Diff from "./Diff.svelte";
  import Icon from "./Icon.svelte";
  import OpenFile from "./OpenFile.svelte";
  import SidePanel from "./SidePanel.svelte";

  type File = { path: string; state: string; diff: string; added: number; removed: number; changed_since: boolean };
  let { file, conversation, canOpen, place, total, kept, busy, onkeep, onundo, onmove, onclose }: { file: File; conversation: string; canOpen: boolean; place: number; total: number; kept: boolean; busy: boolean; onkeep: () => void; onundo: () => void; onmove: (by: number) => void; onclose: () => void } = $props();

  let problem = $state("");
  const rows = $derived(pairs(file.diff));
</script>

{#snippet side(one: Side | null)}
  <span class="number" aria-hidden="true">{one?.number ?? ""}</span><code class="text">{#if one}{#if one.part}{one.text.slice(0, one.part[0])}<mark>{one.text.slice(...one.part)}</mark>{one.text.slice(one.part[1])}{:else}{one.text}{/if}{/if}</code>
{/snippet}

<SidePanel fixed name="compare-panel" panel="compare" usual="min(80rem, 88vw)" kind={t("changes.compare_place", place + 1, total)} title={file.path} closeLabel={t("changes.compare_close")} {onclose}>
  <div class="actions">
    {#if kept}<span class="kept"><Icon name="check" size={16} />{t("changes.kept")}</span>
    {:else}<button type="button" class="button primary" disabled={busy} onclick={onkeep}>{t("changes.keep")}</button>{/if}
    <button type="button" class="button" disabled={busy || file.changed_since} onclick={onundo}>{t("changes.undo_one")}</button>
    {#if file.state !== "deleted"}<OpenFile {conversation} path={file.path} {canOpen} quiet={false} onproblem={(text) => (problem = text)} />{/if}
    <span class="counts"><span class="plus">+{file.added}</span> <span class="minus">−{file.removed}</span></span>
    {#if file.changed_since}<span class="since">{t("changes.changed_since")}</span>{/if}
    {#if total > 1}
      <span class="moves">
        <button type="button" class="button quiet" disabled={place === 0} onclick={() => onmove(-1)}>{t("changes.compare_before")}</button>
        <button type="button" class="button quiet" disabled={place === total - 1} onclick={() => onmove(1)}>{t("changes.compare_next")}</button>
      </span>
    {/if}
  </div>
  {#if problem}<p class="problem" role="alert">{problem}</p>{/if}
  <!-- svelte-ignore a11y_no_noninteractive_tabindex -->
  <div class="scroll" tabindex="0" role="region" aria-label={t("changes.compare_region", file.path)}>
    <div class="two">
      <p class="head"><span>{t("changes.was")}</span><span>{t("changes.is")}</span></p>
      {#each rows as row, index (index)}
        {#if "gap" in row}<p class="gap">⋯ {row.gap}</p>
        {:else}<div class={"row " + row.kind}><div class="half before">{@render side(row.before)}</div><div class="half after">{@render side(row.after)}</div></div>{/if}
      {/each}
    </div>
    <pre class="one"><Diff text={file.diff} /></pre>
  </div>
</SidePanel>

<style>
  .actions,
  .moves,
  .kept {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: var(--space-2);
  }

  .problem {
    margin: 0;
    color: var(--color-danger);
  }

  .moves {
    margin-left: auto;
  }

  .kept {
    min-height: var(--target);
    color: var(--color-accent-text);
    font-weight: 600;
  }

  .counts {
    font-family: var(--font-mono);
    font-size: var(--text-sm);
  }

  .plus {
    color: var(--color-accent-text);
  }

  .minus {
    color: var(--color-danger);
  }

  .since {
    padding: 0 var(--space-2);
    border-radius: var(--radius-pill);
    background: var(--color-warning-soft);
    font-size: var(--text-xs);
    font-weight: 600;
  }

  .scroll {
    container-type: inline-size;
    flex: 1;
    min-height: 0;
    overflow: auto;
    border: 1px solid var(--color-border);
    border-radius: var(--radius-md);
    background: var(--color-code-bg);
    font-size: var(--text-xs);
    line-height: 1.6;
  }

  .head,
  .row {
    display: grid;
    grid-template-columns: minmax(0, 1fr) minmax(0, 1fr);
    margin: 0;
  }

  .head {
    position: sticky;
    top: 0;
    z-index: 1;
    padding-block: var(--space-1);
    border-bottom: 1px solid var(--color-border);
    background: var(--color-surface);
    color: var(--color-text-muted);
    font-weight: 600;
  }

  .head span {
    padding-inline: 3.5rem var(--space-2);
  }

  .half {
    display: grid;
    grid-template-columns: 3rem minmax(0, 1fr);
    min-width: 0;
  }

  .after {
    border-left: 1px solid var(--color-border);
  }

  .number {
    padding-right: var(--space-2);
    color: var(--color-text-muted);
    font-family: var(--font-mono);
    text-align: right;
    user-select: none;
  }

  .text {
    padding-inline: var(--space-1);
    font: inherit;
    font-family: var(--font-mono);
    background: none;
    overflow-wrap: anywhere;
    white-space: pre-wrap;
  }

  .changed .before,
  .removed .before {
    background: var(--color-diff-del);
  }

  .changed .after,
  .added .after {
    background: var(--color-diff-add);
  }

  mark {
    border-radius: 2px;
    background: color-mix(in srgb, currentcolor 18%, transparent);
    color: inherit;
  }

  .gap {
    margin: 0;
    padding: var(--space-1) var(--space-3);
    background: var(--color-surface-raised);
    color: var(--color-text-muted);
    font-family: var(--font-mono);
  }

  .one {
    display: none;
    margin: 0;
    padding: var(--space-2) var(--space-3);
    white-space: pre-wrap;
    overflow-wrap: anywhere;
  }

  @container (max-width: 40rem) {
    .two {
      display: none;
    }

    .one {
      display: block;
    }
  }
</style>
