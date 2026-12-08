<script lang="ts">
  // The skills and learning centre (V2 UI-003), at the top of Settings > Tools: five live figures put together from the routes the skills screen already
  // uses (the skills, the proposals about skills, the archive, the skills from others, the evaluation exports), each one leading to the place below
  // where it is handled. Nothing is duplicated and nothing is decided here: accepting, merging, restoring, validating and exporting stay where they
  // are. A figure that cannot be read says so instead of showing zero.
  import { onMount } from "svelte";
  import { api, ApiError } from "../lib/api";
  import { shown, skillCounts, SKILL_KINDS, thirdPartyCounts, waitingByKind, type InstalledSummary, type ProposalSummary, type SkillSummary } from "../lib/learning_centre";
  import { t } from "../lib/messages";

  let skills = $state<number | null>(null);
  let locked = $state<number | null>(null);
  let waiting = $state<ReturnType<typeof waitingByKind> | null>(null);
  let archived = $state<number | null>(null);
  let third = $state<ReturnType<typeof thirdPartyCounts> | null>(null);
  let exports = $state<number | null>(null);
  let notMigrated = $state(false);
  let loaded = $state(false);

  /** Reads one figure; a refusal or a failure leaves it unread (null), the data update not done yet is told once. */
  async function read<T>(path: string, use: (answer: T) => void): Promise<void> {
    try {
      use(await api<T>("GET", path));
    } catch (cause) {
      if (cause instanceof ApiError && cause.code === "proposals_not_migrated") notMigrated = true;
    }
  }

  onMount(() => {
    void Promise.all([
      read<{ skills: SkillSummary[] }>("/skills", (answer) => {
        const counts = skillCounts(answer.skills);
        skills = counts.total;
        locked = counts.locked;
      }),
      read<{ proposals: ProposalSummary[] }>("/proposals?kind=" + SKILL_KINDS.join(","), (answer) => (waiting = waitingByKind(answer.proposals))),
      read<{ skills: unknown[] }>("/skill-archive", (answer) => (archived = answer.skills.length)),
      read<{ installed: InstalledSummary[] }>("/third-party-skills/installed", (answer) => (third = thirdPartyCounts(answer.installed))),
      read<{ trajectories: unknown[] }>("/learning/trajectories", (answer) => (exports = answer.trajectories.length)),
    ]).then(() => (loaded = true));
  });

  /** Goes to a heading of the page and puts the focus there (the address is a hash: an anchor link would change the screen). */
  function jump(id: string): void {
    const target = document.getElementById(id);
    if (!target) return;
    target.setAttribute("tabindex", "-1");
    target.scrollIntoView({ block: "start" });
    target.focus();
  }
</script>

<section class="centre" aria-labelledby="lc-title">
  <h2 id="lc-title">{t("lc.title")}</h2>
  <p class="muted">{t("lc.intro")}</p>
  {#if !loaded}
    <p class="muted">{t("diag.loading")}</p>
  {:else}
    <ul class="figures" aria-label={t("lc.list")}>
      <li>
        <span class="number">{shown(skills)}</span>
        <span><strong>{t("lc.skills")}</strong><br /><span class="muted">{locked === null ? "" : t("lc.skills_locked", locked)}</span></span>
        <button type="button" class="button quiet" onclick={() => jump("skills-title")}>{t("lc.go")} : {t("lc.skills")}</button>
      </li>
      <li>
        <span class="number">{shown(waiting === null ? null : waiting.total)}</span>
        <span><strong>{t("lc.waiting")}</strong><br /><span class="muted">{waiting === null ? "" : t("lc.waiting_detail", waiting.created, waiting.merged, waiting.archived)}</span></span>
        <button type="button" class="button quiet" onclick={() => jump("skills-title")}>{t("lc.go")} : {t("lc.waiting")}</button>
      </li>
      <li>
        <span class="number">{shown(archived)}</span>
        <span><strong>{t("lc.archive")}</strong><br /><span class="muted">{t("lc.archive_detail")}</span></span>
        <button type="button" class="button quiet" onclick={() => jump("learning-title")}>{t("lc.go")} : {t("lc.archive")}</button>
      </li>
      <li>
        <span class="number">{shown(third === null ? null : third.total)}</span>
        <span><strong>{t("lc.third")}</strong><br /><span class="muted">{third === null ? "" : t("lc.third_detail", third.toValidate)}</span></span>
        <button type="button" class="button quiet" onclick={() => jump("tps-title")}>{t("lc.go")} : {t("lc.third")}</button>
      </li>
      <li>
        <span class="number">{shown(exports)}</span>
        <span><strong>{t("lc.exports")}</strong><br /><span class="muted">{t("lc.exports_detail")}</span></span>
        <a class="button quiet" href="#/settings/knowledge">{t("lc.go")} : {t("lc.exports")}</a>
      </li>
    </ul>
    {#if notMigrated}<p class="muted" role="status">{t("lc.unavailable")}</p>{/if}
    <p class="muted">{t("lc.learn_tip")}</p>
  {/if}
</section>

<style>
  .centre {
    display: flex;
    flex-direction: column;
    gap: var(--space-2);
  }

  h2,
  p {
    margin: 0;
  }

  h2 {
    font-size: var(--text-lg);
  }

  .muted {
    color: var(--color-text-muted);
    font-size: var(--text-sm);
  }

  .figures {
    display: grid;
    grid-template-columns: repeat(auto-fill, minmax(min(100%, 18rem), 1fr));
    gap: var(--space-3);
    margin: 0;
    padding: 0;
    list-style: none;
  }

  .figures li {
    position: relative;
    display: grid;
    grid-template-columns: auto 1fr;
    align-items: center;
    gap: var(--space-2) var(--space-3);
    padding: var(--space-3);
    border: 1px solid var(--color-border);
    border-radius: var(--radius-md);
    background: var(--color-surface);
  }

  .figures li > :last-child {
    grid-column: 1 / -1;
    justify-self: start;
  }

  .number {
    min-width: 2.5rem;
    font-size: var(--text-xl);
    font-weight: 700;
    text-align: center;
  }
</style>
