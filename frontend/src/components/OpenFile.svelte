<script lang="ts">
  // « Open » for a file of the project: with the application of this computer when the browser is on it, else in a new tab of this browser (Lutin in a
  // container, on a server, or read from a phone: src/lutin/shown_files.py).
  import { api } from "../lib/api";
  import { t } from "../lib/messages";
  import { conversationPath, shownUrl } from "../lib/place";
  import { explainError } from "../lib/session_rights";
  import Icon from "./Icon.svelte";

  let { conversation, path, canOpen, quiet = true, onproblem }: { conversation: string; path: string; canOpen: boolean; quiet?: boolean; onproblem: (text: string) => void } = $props();

  async function open(): Promise<void> {
    onproblem("");
    try {
      await api("POST", `${conversationPath("", conversation)}/open-named`, { path });
    } catch (cause) {
      onproblem(explainError(cause));
    }
  }
</script>

{#if canOpen}
  <button type="button" class="button open-file" class:quiet title={t("changes.open_help", path)} onclick={() => void open()}><Icon name="eye" size={16} />{t("changes.open")}<span class="visually-hidden"> {path}</span></button>
{:else}
  <a class="button open-file" class:quiet href={shownUrl(conversation, path)} target="_blank" rel="noopener" title={t("changes.open_tab_help", path)}><Icon name="eye" size={16} />{t("changes.open")}<span class="visually-hidden"> {path}</span></a>
{/if}

<style>
  .open-file {
    display: inline-flex;
    align-items: center;
    gap: var(--space-2);
  }
</style>
