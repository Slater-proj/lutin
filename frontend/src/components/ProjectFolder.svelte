<script lang="ts">
  // The folder of a project: move it with its files, give it the path it was moved to by hand, or take it off the list (nothing in it is deleted).
  import { api, ApiError } from "../lib/api";
  import { t } from "../lib/messages";
  import type { Project, Projects } from "../lib/types";

  let { project, canConfigure, onchanged, onremoved }: { project: Project; canConfigure: boolean; onchanged: (view: Projects) => void; onremoved: (view: Projects) => void } = $props();
  const url = $derived(`/projects/${encodeURIComponent(project.id)}`);

  let parent = $state("");
  let newName = $state("");
  let byHand = $state("");
  let asking = $state(false);
  let removing = $state(false);
  let busy = $state(false);
  let notice = $state("");
  let problem = $state("");

  async function act(action: () => Promise<void>): Promise<void> {
    busy = true;
    problem = "";
    try {
      await action();
    } catch (cause) {
      problem = cause instanceof ApiError ? cause.message || t("error.generic", cause.code) : t("error.generic", String(cause));
    }
    busy = false;
  }

  const move = (): Promise<void> =>
    act(async () => {
      const view = await api<Projects & { new_path: string; left: string[] }>("POST", url + "/move", { parent: parent.trim(), name: newName.trim() });
      asking = false;
      notice = t("projects.moved", view.new_path) + (view.left.length ? " " + t("projects.left", view.left.join(", ")) : "");
      onchanged(view);
    });

  const repath = (): Promise<void> =>
    act(async () => {
      const view = await api<Projects>("PATCH", url, { path: byHand.trim() });
      byHand = "";
      notice = t("projects.repathed");
      onchanged(view);
    });

  const remove = (): Promise<void> => act(async () => onremoved(await api<Projects>("DELETE", url)));
</script>

<section class="project-folder" aria-labelledby="pfolder-title">
  <h3 id="pfolder-title">{t("pfolder.title")}</h3>
  <p class="path">{project.path}</p>
  {#if problem}<p class="problem" role="alert">{problem}</p>{/if}
  {#if notice}<p class="notice" role="status">{notice}</p>{/if}
  {#if canConfigure}
    <form class="line" onsubmit={(event) => (event.preventDefault(), (asking = true))}>
      <label class="field">{t("projects.move_to")}<input type="text" bind:value={parent} autocomplete="off" spellcheck="false" placeholder="D:/work" /></label>
      <label class="field">{t("projects.move_name")}<input type="text" bind:value={newName} autocomplete="off" placeholder={project.name} /></label>
      {#if asking}
        <span class="confirm" role="group" aria-label={t("projects.move_confirm")}>
          <span>{t("projects.move_confirm")}</span>
          <button type="button" class="button primary" disabled={busy} onclick={move}>{t("projects.move_yes")}</button>
          <button type="button" class="button" onclick={() => (asking = false)}>{t("chat.cancel")}</button>
        </span>
      {:else}
        <button type="submit" class="button" disabled={busy || !parent.trim()}>{t("projects.move")}</button>
      {/if}
    </form>
    <form class="line" onsubmit={(event) => (event.preventDefault(), void repath())}>
      <label class="field">{t("projects.by_hand")}<input type="text" bind:value={byHand} autocomplete="off" spellcheck="false" /></label>
      <button type="submit" class="button" disabled={busy || !byHand.trim()}>{t("projects.repath")}</button>
    </form>
    {#if removing}
      <div class="confirm" role="group" aria-label={t("projects.remove_confirm", project.name)}>
        <span>{t("projects.remove_confirm", project.name)}</span>
        <button type="button" class="button danger" disabled={busy} onclick={remove}>{t("projects.remove_yes")}</button>
        <button type="button" class="button" onclick={() => (removing = false)}>{t("chat.cancel")}</button>
      </div>
    {:else}
      <div><button type="button" class="button danger" disabled={busy} onclick={() => (removing = true)}>{t("projects.remove")}</button></div>
    {/if}
  {:else}
    <p class="muted">{t("devices.only_here")}</p>
  {/if}
</section>

<style>
  .project-folder {
    display: flex;
    flex-direction: column;
    gap: var(--space-4);
    padding: var(--space-4);
    border: 1px solid var(--color-border);
    border-radius: var(--radius-lg);
    background: var(--color-surface);
  }

  h3 {
    margin: 0;
    font-size: var(--text-md);
  }

  .path {
    overflow-wrap: anywhere;
    color: var(--color-text-muted);
    font-family: var(--font-mono);
    font-size: var(--text-sm);
  }

  .line {
    display: flex;
    flex-wrap: wrap;
    align-items: end;
    gap: var(--space-2);
  }

  .field {
    display: flex;
    flex: 1 1 14rem;
    flex-direction: column;
    gap: var(--space-1);
  }

  input {
    min-height: var(--target);
    padding: 0 var(--space-3);
    border: 1px solid var(--color-border-strong);
    border-radius: var(--radius-md);
    background: var(--color-bg);
    color: var(--color-text);
    font: inherit;
  }

  p {
    margin: 0;
  }

  .muted {
    color: var(--color-text-muted);
    font-size: var(--text-sm);
  }

  .notice {
    color: var(--color-accent-text);
  }

  .problem {
    padding: var(--space-2) var(--space-3);
    border: 1px solid var(--color-danger);
    border-radius: var(--radius-md);
    background: var(--color-danger-soft);
  }
</style>
