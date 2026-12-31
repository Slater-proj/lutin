<script lang="ts">
  // The last request answered by another model of this machine, beside the answer of the conversation (3.0 C.2): one reads both, sees how long the second
  // one took, and keeps the one that is better. The second model reads the conversation alone, without tools or memory: said here, so that the two are
  // compared for what they are. Closing the panel stops it.
  import { onDestroy } from "svelte";
  import { api } from "../lib/api";
  import { decimal } from "../lib/charts";
  import { language, t } from "../lib/messages";
  import { explainError } from "../lib/session_rights";
  import Icon from "./Icon.svelte";
  import LutinFace from "./LutinFace.svelte";
  import Markdown from "./Markdown.svelte";
  import SidePanel from "./SidePanel.svelte";

  type Second = { state: "running" | "done" | "failed" | "stopped"; model: string; text: string; first: string; error: string; kept: boolean; seconds: number; tokens: number; tokens_per_s: number | null };
  let { conversation, model, request, onchanged, onclose }: { conversation: string; model: string; request: string; onchanged: () => Promise<void>; onclose: () => void } = $props();

  const PERIOD = 350;
  // One panel per comparison: whoever opens it gives it a key, so what it was opened with does not change.
  // svelte-ignore state_referenced_locally
  const path = `/conversations/${encodeURIComponent(conversation)}/second-answer`;
  let view = $state<Second | null>(null);
  let problem = $state("");
  let saving = $state(false);
  let timer: ReturnType<typeof setTimeout> | undefined;
  let gone = false;

  const running = $derived(!problem && (!view || view.state === "running"));
  const figures = $derived(
    view && view.state !== "running" ? [t("second.seconds", decimal(view.seconds, language())), ...(view.tokens_per_s === null ? [] : [t("second.speed", decimal(view.tokens_per_s, language()))])].join(" · ") : "",
  );

  async function ask(): Promise<void> {
    problem = "";
    view = null;
    try {
      const started = await api<Second>("POST", path, { model });
      if (gone) return void api("DELETE", path).catch(() => undefined); // closed before the answer came: nothing is left running
      view = started;
      next();
    } catch (cause) {
      problem = explainError(cause);
    }
  }

  function next(): void {
    if (!gone && view?.state === "running") timer = setTimeout(() => void follow(), PERIOD);
  }

  async function follow(): Promise<void> {
    try {
      const read = await api<Second>("GET", path);
      if (gone) return;
      view = read;
      next();
    } catch (cause) {
      if (!gone) problem = explainError(cause);
    }
  }

  async function keep(second: boolean): Promise<void> {
    saving = true;
    problem = "";
    try {
      view = await api<Second>("POST", path + "/keep", { second });
      await onchanged();
    } catch (cause) {
      problem = explainError(cause);
    }
    saving = false;
  }

  void ask();
  onDestroy(() => {
    gone = true;
    clearTimeout(timer);
    if (view) void api("DELETE", path).catch(() => undefined);
  });
</script>

{#snippet inUse()}<span class="kept"><Icon name="check" size={16} />{t("second.in_use")}</span>{/snippet}

<SidePanel fixed name="second-panel" panel="compare" usual="min(80rem, 88vw)" kind={t("second.kind")} title={request} closeLabel={t("second.close")} {onclose}>
  <p class="note">{t("second.note")}</p>
  {#if problem}<p class="problem" role="alert">{problem}{" "}{#if !view || view.state !== "done"}<button type="button" class="button" onclick={() => void ask()}>{t("second.again")}</button>{/if}</p>{/if}
  <div class="room">
    <div class="two">
      <section class:chosen={!!view && !view.kept} aria-labelledby="second-first">
        <header>
          <h3 id="second-first">{t("second.first")}</h3>
          {#if view?.kept}<button type="button" class="button" disabled={saving} onclick={() => void keep(false)}>{t("second.keep_first")}</button>{:else}{@render inUse()}{/if}
        </header>
        <!-- svelte-ignore a11y_no_noninteractive_tabindex -->
        <div class="answer" tabindex="0" role="region" aria-labelledby="second-first"><Markdown source={view?.first ?? ""} /></div>
      </section>
      <section class="other" class:chosen={!!view?.kept} aria-labelledby="second-other" aria-busy={running}>
        <header>
          <h3 id="second-other">{model}</h3>
          {#if view?.kept}{@render inUse()}
          {:else if view?.state === "done"}<button type="button" class="button primary" disabled={saving} onclick={() => void keep(true)}>{t("second.keep")}</button>{/if}
          {#if figures}<span class="figures">{figures}</span>{/if}
        </header>
        <!-- svelte-ignore a11y_no_noninteractive_tabindex -->
        <div class="answer" tabindex="0" role="region" aria-labelledby="second-other">
          {#if view?.text}<Markdown source={view.text} fresh={running} />{/if}
          {#if running}<p class="wait" role="status"><LutinFace mood="thinking" size={22} />{t(view?.text ? "second.writing" : "second.loading", model)}</p>
          {:else if view?.state === "failed"}<p class="problem" role="alert">{t("second.failed", view.error)}{" "}<button type="button" class="button" onclick={() => void ask()}>{t("second.again")}</button></p>{/if}
        </div>
      </section>
    </div>
  </div>
</SidePanel>

<style>
  .note {
    max-width: 120ch;
    margin: 0;
    color: var(--color-text-muted);
    font-size: var(--text-sm);
  }

  .problem {
    margin: 0;
    color: var(--color-danger);
  }

  .room {
    container-type: inline-size;
    flex: 1;
    min-height: 0;
    overflow: auto;
  }

  .two {
    display: grid;
    grid-template: auto minmax(0, 1fr) / minmax(0, 1fr) minmax(0, 1fr);
    column-gap: var(--space-3);
    height: 100%;
  }

  /* The two heads have the same height, whatever each says. */
  section {
    display: grid;
    grid-row: span 2;
    grid-template-rows: subgrid;
    min-width: 0;
    min-height: 0;
    overflow: hidden;
    border: 1px solid var(--color-border);
    border-radius: var(--radius-md);
    background: var(--color-surface);
    transition: border-color var(--motion-base) var(--ease-standard);
  }

  .chosen {
    border-color: var(--color-accent);
  }

  header {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    align-content: start;
    gap: var(--space-1) var(--space-3);
    min-height: calc(var(--target) + 2 * var(--space-2));
    padding: var(--space-2) var(--space-3);
    border-bottom: 1px solid var(--color-border);
    background: var(--color-surface-raised);
  }

  h3 {
    flex: 1;
    min-width: 8rem;
    margin: 0;
    font-size: var(--text-md);
    font-weight: var(--weight-strong);
    overflow-wrap: anywhere;
  }

  .kept {
    display: inline-flex;
    align-items: center;
    gap: var(--space-1);
    color: var(--color-accent-text);
    font-size: var(--text-sm);
    font-weight: var(--weight-strong);
  }

  .figures {
    flex-basis: 100%;
    color: var(--color-text-muted);
    font-size: var(--text-sm);
    font-variant-numeric: tabular-nums;
  }

  .answer {
    min-height: 0;
    padding: var(--space-3);
    overflow: auto;
  }

  .wait {
    display: flex;
    align-items: center;
    gap: var(--space-2);
    margin: 0;
    color: var(--color-text-muted);
  }

  /* One under the other: the panel scrolls, not each answer. The new one comes first, it is what one waits for. */
  @container (max-width: 40rem) {
    .two {
      grid-template: none / minmax(0, 1fr);
      row-gap: var(--space-3);
      height: auto;
    }

    section {
      grid-row: auto;
      grid-template-rows: auto auto;
    }

    .answer {
      overflow: visible;
    }

    .other {
      order: -1;
    }
  }
</style>
