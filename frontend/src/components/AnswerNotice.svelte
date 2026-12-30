<script lang="ts">
  // Settings › General › Display: told when a long answer is ready (lib/answer_notice.ts). The box is the person's choice, always theirs to make; the line
  // under it says what the browser does with it.
  import { onMount } from "svelte";
  import { askBrowser, noticeState, turnNotice, watchBrowser, type NoticeState } from "../lib/answer_notice";
  import { t, type MessageKey } from "../lib/messages";

  let shown = $state<NoticeState>(noticeState());
  const refresh = (): void => void (shown = noticeState());

  async function ask(): Promise<void> {
    shown = await askBrowser();
  }

  function change(event: Event & { currentTarget: HTMLInputElement }): void {
    shown = turnNotice(event.currentTarget.checked);
    event.currentTarget.checked = shown !== "off"; // a browser that keeps nothing
    void ask();
  }

  onMount(() => watchBrowser(refresh));
</script>

<div class="notice-choice" data-state={shown}>
  <label><input type="checkbox" id="answer-notice" checked={shown !== "off"} aria-describedby="answer-notice-help" onchange={change} />{t("notice.setting")}</label>
  <p id="answer-notice-help" role="status">{t((shown === "off" || shown === "on" ? "notice.help" : "notice." + shown) as MessageKey)}</p>
  {#if shown === "waiting"}<p><button type="button" class="button" onclick={ask}>{t("notice.ask")}</button></p>{/if}
</div>

<style>
  label {
    display: inline-flex;
    align-items: center;
    gap: var(--space-2);
    min-height: var(--target);
    cursor: pointer;
  }

  input {
    flex: none;
    width: 1.15rem;
    height: 1.15rem;
    accent-color: var(--color-accent);
  }

  p {
    margin: 0;
    color: var(--color-text-muted);
    font-size: var(--text-sm);
  }
</style>
