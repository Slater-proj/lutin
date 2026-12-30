<script lang="ts">
  // The few choices that change the most how Lutin behaves, asked once at the first launch: where answers come from, what it may do alone, what stays free for
  // the rest of the PC. Each is kept as soon as it is changed, has a value that suits most people, and is found again in Settings.
  import { onMount } from "svelte";
  import { api } from "../lib/api";
  import { PLACES, type AnswerPlace } from "../lib/answer_place";
  import { t, type MessageKey } from "../lib/messages";
  import { may } from "../lib/rights.svelte";
  import { explainError } from "../lib/session_rights";
  import AnswerNotice from "./AnswerNotice.svelte";
  import Box from "./Box.svelte";
  import SettingGroup from "./SettingGroup.svelte";

  const USES = ["", "nothing", "office", "games"] as const;
  let chosen = $state<{ answer_place: AnswerPlace; pc_use: (typeof USES)[number] } | null>(null);
  let problem = $state("");

  onMount(() => {
    api<{ answer_place: AnswerPlace; pc_use: (typeof USES)[number] }>("GET", "/settings").then(({ answer_place, pc_use }) => (chosen = { answer_place, pc_use: pc_use ?? "" }), (cause: unknown) => (problem = explainError(cause)));
  });

  async function save(path: string, patch: Partial<NonNullable<typeof chosen>>): Promise<void> {
    if (!chosen) return;
    const before = chosen;
    chosen = { ...chosen, ...patch };
    problem = "";
    try {
      await api("PATCH", path, patch);
    } catch (cause) {
      chosen = before;
      problem = explainError(cause);
    }
  }
</script>

<div class="essentials">
  {#if chosen}
    <Box>
      <div class="two">
        <label><strong>{t("place.title")}</strong>
          <select value={chosen.answer_place} disabled={!may()} aria-describedby="essential-place" onchange={(event) => void save("/settings/tool-safety", { answer_place: event.currentTarget.value as AnswerPlace })}>
            {#each PLACES as place (place)}<option value={place}>{t(`place.${place}` as MessageKey)}</option>{/each}
          </select>
          <small id="essential-place">{t(`place.${chosen.answer_place}_help` as MessageKey)}{#if chosen.answer_place === "prefer_online" || chosen.answer_place === "online_only"}{" " + t("setup.yours_key")}{/if}</small>
        </label>
        <label><strong>{t("setup.yours_pc")}</strong>
          <select value={chosen.pc_use} aria-describedby="essential-pc" onchange={(event) => void save("/settings", { pc_use: event.currentTarget.value as (typeof USES)[number] })}>
            {#each USES as use (use)}<option value={use}>{t((use ? `reserve.use.${use}` : "setup.yours_pc_auto") as MessageKey)}</option>{/each}
          </select>
          <small id="essential-pc">{t((chosen.pc_use ? `reserve.use_help.${chosen.pc_use}` : "setup.yours_pc_auto_help") as MessageKey)}</small>
        </label>
      </div>
    </Box>
  {/if}
  {#if problem}<p class="problem" role="alert">{problem}</p>{/if}
  <SettingGroup group="essentials" />
  <Box><AnswerNotice /></Box>
</div>

<style>
  .essentials {
    display: flex;
    flex-direction: column;
    gap: var(--space-4);
    text-align: start;
  }

  .two {
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(min(100%, 16rem), 1fr));
    gap: var(--space-4) var(--space-5);
  }

  label {
    display: flex;
    flex-direction: column;
    gap: var(--space-1);
  }

  small {
    color: var(--color-text-muted);
    font-size: var(--text-sm);
  }

  .problem {
    margin: 0;
    color: var(--color-danger);
  }
</style>
