<script lang="ts">
  // Settings › General › Display: told by the browser when a long answer is ready (lib/answer_notice.ts).
  import { noticeState, turnNotice, type NoticeState } from "../lib/answer_notice";
  import { t } from "../lib/messages";

  let shown = $state<NoticeState>(noticeState());

  async function change(event: Event & { currentTarget: HTMLInputElement }): Promise<void> {
    const box = event.currentTarget;
    shown = await turnNotice(box.checked);
    box.checked = shown === "on"; // the browser may have refused
  }
</script>

<div class="notice-choice">
  <label><input type="checkbox" id="answer-notice" checked={shown === "on"} disabled={shown === "blocked" || shown === "unavailable"} aria-describedby="answer-notice-help" onchange={change} />{t("notice.setting")}</label>
  <p id="answer-notice-help" role="status">{t(shown === "blocked" ? "notice.blocked" : shown === "unavailable" ? "notice.unavailable" : "notice.help")}</p>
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
