<script lang="ts">
  // The review of a third-party skill before it is copied into a project, shared by the Settings page and the store: what the server found in it (hidden orders, downloads, scripts), each risk
  // accepted on its own, and a second press to really copy it. A skill is text the model follows; nothing is ever run. Both ways to install (the store and the Settings) go through here, so the checks are the same.
  import { may } from "../lib/rights.svelte";
  import { api, ApiError } from "../lib/api";
  import Described from "./Described.svelte";
  import { formatBytes } from "../lib/format";
  import { language, t } from "../lib/messages";
  import { canInstall, installBody, lacksLicense, type SkillCard } from "../lib/thirdskills";

  type Props = {
    card: SkillCard;
    /** The name of the installed copy this card replaces (an update), or "" for a new installation. */
    updating?: string;
    projects: { id: string; name: string }[];
    /** The project selected first (the current one). */
    project: string;
    offline: boolean;
    onclose: () => void;
    /** Called after the files were copied: the name Lutin gave the skill, the project, and whether it replaced a copy. */
    ondone: (name: string, project: string, replaced: boolean) => void;
  };
  let { card, updating = "", projects, project: initial, offline, onclose, ondone }: Props = $props();

  const lang = language();
  // svelte-ignore state_referenced_locally -- the project offered first; the person changes it in the form
  let project = $state(initial);
  let acceptDanger = $state(false);
  let acceptNoLicense = $state(false);
  let confirming = $state(false);
  let busy = $state(false);
  let problem = $state("");

  const projectName = (id: string): string => projects.find((entry) => entry.id === id)?.name ?? id;

  function explain(cause: unknown): string {
    if (cause instanceof ApiError) {
      if (cause.code === "configurator") return t("tps.only_here");
      if (cause.code === "offline") return t("tps.offline");
      return cause.message || (cause.code === "unreachable" ? t("error.unreachable") : t("error.generic", cause.code));
    }
    return t("error.generic", String(cause));
  }

  // The first press only asks; the files are copied on the second, once the page has said what is about to happen.
  async function install(event: SubmitEvent): Promise<void> {
    event.preventDefault();
    if (!confirming) {
      confirming = true;
      return;
    }
    if (busy) return;
    busy = true;
    try {
      problem = "";
      const body = installBody(card, project, { danger: acceptDanger, noLicense: acceptNoLicense }, true);
      const base = "/third-party-skills";
      const where = updating ? `${base}/installed/${encodeURIComponent(updating)}/update` : base + "/install";
      if (updating) {
        delete body.repo;
        delete body.dir;
      }
      const answer = await api<{ name: string }>("POST", where, body);
      ondone(answer.name, project, updating !== "");
    } catch (cause) {
      problem = explain(cause);
    }
    busy = false;
  }
</script>

<div class="panel cardpanel" role="region" aria-labelledby="tps-card-title">
  <h3 id="tps-card-title">{updating ? t("tps.card_update", card.name) : t("tps.card_title", card.name)}</h3>
  <p class="muted">{card.repo}{card.dir ? "/" + card.dir : ""}</p>
  {#if card.description}<Described text={card.description} lang="en" lines={6} />{/if}
  <p class="muted">{lacksLicense(card) ? t("tps.no_license") : t("tps.license", card.license || t("tps.license_elsewhere"))} · {t("tps.files", card.file_count)} · {formatBytes(card.bytes, lang)} · {t("tps.tokens", card.tokens)}</p>
  {#if card.heavy}<p class="warn">{t("tps.heavy")}</p>{/if}
  {#if !card.installable}<p class="problem">{t("tps.too_big")}</p>{/if}
  {#if card.findings.length > 0}
    <h4>{t("tps.findings")}</h4>
    <ul class="list findings">
      {#each card.findings as finding, index (index)}
        <li class="finding">
          <span class="badge {finding.severity === 'danger' ? 'bad' : 'warning'}">{finding.severity === "danger" ? t("tps.sev_danger") : t("tps.sev_attention")}</span>
          {finding.explanation} <span class="muted">({finding.file}:{finding.line})</span>
          <code class="excerpt">{finding.excerpt}</code>
        </li>
      {/each}
    </ul>
  {:else}
    <p class="empty">{t("tps.no_findings")}</p>
  {/if}
  <details>
    <summary>{t("tps.files_show")}</summary>
    <ul class="plain">{#each card.files as file (file.path)}<li>{file.path} <span class="muted">{formatBytes(file.bytes, lang)}</span></li>{/each}</ul>
  </details>
  <details>
    <summary>{t("tps.text_show")}</summary>
    <textarea class="text" readonly rows="12" aria-label={t("tps.text_show")} value={card.text}></textarea>
    {#if card.text_truncated}<p class="muted">{t("tps.text_cut")}</p>{/if}
  </details>

  <form class="install" onsubmit={install}>
    {#if !updating && projects.length > 0}
      <label for="tps-project">{t("tps.project")}</label>
      <select id="tps-project" bind:value={project} onchange={() => (confirming = false)}>
        {#each projects as entry (entry.id)}<option value={entry.id}>{entry.name}</option>{/each}
      </select>
    {/if}
    {#if card.severity === "danger"}
      <label class="check"><input type="checkbox" bind:checked={acceptDanger} onchange={() => (confirming = false)} /> {t("tps.accept_danger")}</label>
    {/if}
    {#if lacksLicense(card)}
      <label class="check"><input type="checkbox" bind:checked={acceptNoLicense} onchange={() => (confirming = false)} /> {t("tps.accept_license")}</label>
    {/if}
    {#if confirming}<p class="warn" role="status">{t("tps.install_confirm", card.file_count, card.name, projectName(project))}</p>{/if}
    {#if problem}<p class="problem" role="alert">{problem}</p>{/if}
    <div class="actions">
      <button type="submit" class="button primary" disabled={busy || offline || !may() || !project || !canInstall(card, { danger: acceptDanger, noLicense: acceptNoLicense })}>
        {confirming ? t("tps.install_yes") : updating ? t("tps.update") : t("tps.install")}
      </button>
      <button type="button" class="button" onclick={onclose}>{t("chat.cancel")}</button>
    </div>
  </form>
</div>

<style>
  h3,
  h4,
  p {
    margin: 0;
  }

  h3 {
    font-size: var(--text-md);
  }

  h4 {
    font-size: var(--text-sm);
  }

  .muted {
    color: var(--color-text-muted);
    font-size: var(--text-sm);
  }

  .panel {
    display: flex;
    flex-direction: column;
    gap: var(--space-2);
    padding: var(--space-4);
    border: 1px solid var(--color-border);
    border-radius: var(--radius-lg);
    background: var(--color-surface);
  }

  summary {
    cursor: pointer;
  }

  .list,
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

  .install {
    display: flex;
    flex-direction: column;
    gap: var(--space-2);
  }

  .check {
    display: flex;
    align-items: flex-start;
    gap: var(--space-2);
    font-weight: 400;
  }

  .empty {
    padding: var(--space-3);
    border: 1px dashed var(--color-border-strong);
    border-radius: var(--radius-md);
    color: var(--color-text-muted);
  }

  label {
    font-weight: 600;
  }

  select {
    max-width: 24rem;
    min-height: var(--target);
    padding: var(--space-2) var(--space-3);
    border: 1px solid var(--color-border-strong);
    border-radius: var(--radius-md);
    background: var(--color-bg);
    color: var(--color-text);
    font: inherit;
  }

  .badge {
    padding: 0 var(--space-2);
    border-radius: var(--radius-pill);
    background: var(--color-surface-raised);
    color: var(--color-text);
    font-size: var(--text-xs);
    font-weight: 600;
  }

  .badge.bad {
    background: var(--color-danger-soft);
    color: var(--color-danger);
  }

  .finding {
    display: flex;
    flex-wrap: wrap;
    align-items: baseline;
    gap: var(--space-2);
    font-size: var(--text-sm);
  }

  .excerpt {
    flex-basis: 100%;
    overflow-wrap: anywhere;
    color: var(--color-text-muted);
  }

  .text {
    box-sizing: border-box;
    width: 100%;
    padding: var(--space-3);
    border: 1px solid var(--color-border);
    border-radius: var(--radius-md);
    background: var(--color-bg);
    color: var(--color-text);
    font: inherit;
    font-size: var(--text-sm);
    resize: vertical;
  }

  .problem,
  .warn {
    color: var(--color-danger);
    font-size: var(--text-sm);
  }
</style>
