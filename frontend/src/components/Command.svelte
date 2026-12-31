<script lang="ts">
  // A command to run elsewhere (on the machine of a container), whole and ready to copy.
  import { copyText } from "../lib/clipboard";
  import { t } from "../lib/messages";

  let { text }: { text: string } = $props();
  let copied = $state(false);

  const copy = (): Promise<void> => copyText(text).then(() => void (copied = true));
</script>

<span class="command"><code>{text}</code><button type="button" class="button quiet" onclick={() => void copy()}>{t(copied ? "md.copied" : "md.copy")}</button></span>

<style>
  .command {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: var(--space-2);
    margin: var(--space-1) 0;
  }

  code {
    padding: var(--space-1) var(--space-2);
    border-radius: var(--radius-sm);
    background: var(--color-code-bg);
    overflow-wrap: anywhere;
    user-select: all;
  }
</style>
