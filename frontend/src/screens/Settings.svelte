<script lang="ts">
  // The Settings screen: what applies everywhere, by default. What rules one thing is beside it (lib/settings.ts, GROUP_PLACES): the memory in Memory, this
  // machine and the devices in Machines, the skills in Extensions.
  // One section is shown at a time, named in the address (#/settings/<section>); on a phone #/settings is the list of sections.
  import { onMount } from "svelte";
  import AnswerNotice from "../components/AnswerNotice.svelte";
  import ApprovalRules from "../components/ApprovalRules.svelte";
  import AuxiliaryModels from "../components/AuxiliaryModels.svelte";
  import Backup from "../components/Backup.svelte";
  import Box from "../components/Box.svelte";
  import DisplayChoice from "../components/DisplayChoice.svelte";
  import FollowedJobs from "../components/FollowedJobs.svelte";
  import GithubAccount from "../components/GithubAccount.svelte";
  import HelperPrograms from "../components/HelperPrograms.svelte";
  import LanguageChoice from "../components/LanguageChoice.svelte";
  import LocalMetrics from "../components/LocalMetrics.svelte";
  import LutinVersion from "../components/LutinVersion.svelte";
  import Offline from "../components/Offline.svelte";
  import Replay from "../components/Replay.svelte";
  import Screen from "../components/Screen.svelte";
  import SecretVault from "../components/SecretVault.svelte";
  import Sections from "../components/Sections.svelte";
  import SecurityCentre from "../components/SecurityCentre.svelte";
  import SettingGroup from "../components/SettingGroup.svelte";
  import Storage from "../components/Storage.svelte";
  import VoiceChoice from "../components/VoiceChoice.svelte";
  import WebSearch from "../components/WebSearch.svelte";
  import Workspaces from "../components/Workspaces.svelte";
  import { SETTINGS_GROUPS, visibleGroups } from "../lib/menu_groups";
  import { t, type MessageKey } from "../lib/messages";
  import { createPart } from "../lib/part.svelte";
  import { createSettings } from "../lib/setting_values.svelte";
  import { SECTIONS, type GroupId, type Part } from "../lib/settings";

  const place = createPart(SETTINGS_GROUPS);
  const settings = createSettings();
  onMount(() => settings.start());
</script>

{#snippet part(name: Part)}
  {#if name === "language"}
    <Box>
      <section aria-labelledby="g-language">
        <h2 id="g-language">{t("settings.language")}</h2>
        <LanguageChoice />
      </section>
    </Box>
  {:else if name === "display"}
    <Box>
      <section aria-labelledby="g-display">
        <h2 id="g-display">{t("settings.display")}</h2>
        <DisplayChoice />
        <AnswerNotice />
      </section>
    </Box>
    <Box>
      <section aria-labelledby="g-voice">
        <h2 id="g-voice">{t("voice.title")}</h2>
        <VoiceChoice />
      </section>
    </Box>
  {:else if name === "backup"}
    <Box><Backup /></Box>
  {:else if name === "lutin_version"}
    <Box><LutinVersion /></Box>
  {:else if name === "helpers"}
    <Box><HelperPrograms /></Box>
  {:else if name === "storage"}
    <Box><Storage /></Box>
  {:else if name === "github"}
    <Box><GithubAccount /></Box>
  {:else if name === "offline"}
    <Box><Offline /></Box>
  {:else if name === "web_search"}
    <Box><WebSearch /></Box>
  {:else if name === "approval_rules"}
    <Box><ApprovalRules /></Box>
  {:else if name === "auxiliary_models"}
    <Box><AuxiliaryModels /></Box>
  {:else if name === "security_overview"}
    <Box><SecurityCentre /></Box>
    <Box><SecretVault /></Box>
  {:else if name === "followed_jobs"}
    <Box><FollowedJobs /></Box>
  {:else if name === "workspaces"}
    <Box><Workspaces /></Box>
  {:else if name === "metrics"}
    <Box><LocalMetrics /></Box>
  {:else if name === "replay"}
    <Box><Replay /></Box>
  {:else}
    <SettingGroup group={name as GroupId} from={settings} />
  {/if}
{/snippet}

<Screen name="settings" title={t("settings.title")} intro={t("settings.intro")}>
  {#snippet aside()}<p class="saved" role="status">{#if settings.saved}✓ {t("settings.saved")} · {settings.saved}{/if}</p>{/snippet}
  {#if settings.problem}<p class="problem" role="alert">{settings.problem}</p>{/if}
  {#if !settings.values && !settings.problem}
    <p>{t("settings.loading")}</p>
  {:else}
    <!-- the settings could not be read: the other parts (backup, diagnostics…) stay reachable, the fields wait for « Try again » -->
    {#if !settings.values}<p><button type="button" class="button" onclick={settings.load}>{t("setup.retry")}</button></p>{/if}
    <Sections ids={place.ids} groups={visibleGroups(SETTINGS_GROUPS, settings.values?.advanced === true, place.chosen)} groupLabel={(id) => t(("settings.group." + id) as MessageKey)} label={(id) => t(("settings.s." + id) as MessageKey)} base="#/settings" navLabel={t("settings.sections")} backLabel={t("settings.back")} chosen={place.chosen}>
      {#each SECTIONS[place.current] as name (name)}{@render part(name)}{/each}
    </Sections>
  {/if}
</Screen>

<style>
  section {
    display: flex;
    flex-direction: column;
    gap: var(--space-3);
  }

  h2 {
    margin: 0;
    font-size: var(--text-lg);
  }

  .saved {
    margin: 0;
    color: var(--color-accent-text);
    font-size: var(--text-sm);
  }

  .problem {
    margin: 0;
    color: var(--color-danger);
  }
</style>
