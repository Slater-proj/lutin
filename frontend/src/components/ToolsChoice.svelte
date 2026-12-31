<script lang="ts">
  // What Lutin may use and do in this conversation. The two automatic approvals are never inherited from the settings of the machine: they are off until
  // switched on here, for this conversation only. The button shows what is on, so nothing has to be opened to know it.
  import Icon, { type IconName } from "./Icon.svelte";
  import Pop from "./Pop.svelte";
  import { t } from "../lib/messages";
  import { switchesOn, type OptionSwitch } from "../lib/conversation_options";
  import { addressOf } from "../lib/projects_page";
  import type { ConversationOptions } from "../lib/types";

  let { options, offline = false, project = "", onchange }: {
    options: ConversationOptions;
    offline?: boolean;
    /** The project this conversation works in: its skills, connectors and permissions are chosen on its page. */
    project?: string;
    onchange: (patch: Partial<ConversationOptions>) => void;
  } = $props();

  let open = $state(false);
  const ICONS: Record<OptionSwitch, IconName> = { web: "web", thinking: "decision", auto_approve_writes: "pencil", auto_approve_commands: "terminal", dry_run: "eye", plan_first: "list" };
  const SHORT = {
    web: "opt.web_short", thinking: "opt.thinking_short", auto_approve_writes: "opt.auto_writes_on", auto_approve_commands: "opt.auto_commands_on", dry_run: "opt.dry_run_on", plan_first: "opt.plan_first_on",
  } as const;
  const on = $derived(switchesOn(options, offline));
  const risky = $derived(options.auto_approve_writes || options.auto_approve_commands);
</script>

{#snippet line(key: OptionSwitch, label: string, help: string, disabled = false)}
  <label class="line">
    <span class="drawing"><Icon name={ICONS[key]} size={18} /></span>
    <span class="words">{label}<small>{help}</small></span>
    <input type="checkbox" role="switch" data-option={key} checked={options[key] && !disabled} {disabled} onchange={(event) => onchange({ [key]: event.currentTarget.checked })} />
  </label>
{/snippet}

<Pop kind="tools" wide bind:open name={t("opt.tools_title")} title={t("opt.tools_title")}
  label={t("opt.tools_button", on.length ? on.map((key) => t(SHORT[key])).join(", ") : t("opt.tools_none"))}>
  {#snippet trigger()}
    <Icon name="settings" size={18} /><span class="pick-text">{t("opt.tools")}</span>
    {#if on.length}<span class="on" class:risky aria-hidden="true">{#each on as key (key)}<span class={"sign sign-" + key} title={t(SHORT[key])}><Icon name={ICONS[key]} size={15} /></span>{/each}</span>{/if}
    <Icon name="chevron" size={14} />
  {/snippet}
  <div class="lines" role="group" aria-label={t("opt.essentials")}>
    {@render line("web", t("opt.web"), t(offline ? "opt.web_offline" : "opt.web_help"), offline)}
    {@render line("thinking", t("opt.thinking"), t("opt.thinking_help"))}
    {@render line("plan_first", t("opt.plan_first"), t("opt.plan_first_help"))}
    {@render line("dry_run", t("opt.dry_run"), t("opt.dry_run_help"))}
  </div>
  <fieldset class="approvals">
    <legend class="pop-group">{t("opt.approvals")}</legend>
    <p class="pop-note">{t("opt.approvals_help")}</p>
    {@render line("auto_approve_writes", t("opt.auto_writes"), t("opt.auto_writes_help"))}
    {@render line("auto_approve_commands", t("opt.auto_commands"), t("opt.auto_commands_help"))}
  </fieldset>
  <p class="pop-note">{t("opt.always_asked")}</p>
  {#if project}
    <nav class="pop-links" aria-label={t("opt.of_project")}>
      <a href={addressOf(project, "tools")} onclick={() => (open = false)}>{t("opt.project_tools")}</a>
      <a href={addressOf(project, "permissions")} onclick={() => (open = false)}>{t("opt.project_permissions")}</a>
    </nav>
  {/if}
</Pop>

<style>
  .on {
    display: inline-flex;
    gap: var(--space-1);
    padding: 0.2rem var(--space-2);
    border-radius: var(--radius-pill);
    background: var(--color-accent-soft);
    color: var(--color-accent-text);
  }

  .on.risky {
    background: var(--color-warning-soft);
    color: var(--color-text);
  }

  .sign {
    display: inline-flex;
  }

  .lines {
    display: flex;
    flex-direction: column;
  }

  .line {
    display: flex;
    align-items: center;
    gap: var(--space-3);
    min-height: var(--target);
    padding: var(--space-1) var(--space-2);
    border-radius: var(--radius-md);
    cursor: pointer;
  }

  .line:hover {
    background: var(--color-surface-raised);
  }

  .line:has(input:disabled) {
    cursor: not-allowed;
  }

  .drawing {
    display: inline-flex;
    color: var(--color-text-muted);
  }

  .words {
    flex: 1;
    min-width: 0;
    font-weight: var(--weight-strong);
  }

  .approvals {
    display: flex;
    flex-direction: column;
    gap: var(--space-1);
    min-width: 0;
    margin: 0;
    padding: var(--space-2) 0;
    border: 1px solid var(--color-warning);
    border-radius: var(--radius-md);
  }
</style>
