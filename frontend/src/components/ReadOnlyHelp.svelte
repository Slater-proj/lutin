<script lang="ts">
  // A device that only reads (SECURITY-017): said once, with the way out that works where Lutin runs. It cannot give itself the right to write: a new
  // code does. In a container nobody sits « on Lutin's computer »: the command is given, ready to copy, then the page that takes the code.
  import { copyText } from "../lib/clipboard";
  import { t } from "../lib/messages";
  import { rights } from "../lib/rights.svelte";

  let { text }: { text: string } = $props();
  const COMMAND = "docker exec lutin lutin pin --write";
  let copied = $state(false);

  const copy = (): Promise<void> => copyText(COMMAND).then(() => void (copied = true));
</script>

<div class="read-only" role="note">
  <p><strong>{text}</strong></p>
  <details>
    <summary>{t("readonly.how")}</summary>
    <ol>
      {#if rights.docker}
        <li>
          {t("readonly.docker_step")}
          <span class="command"><code>{COMMAND}</code><button type="button" class="button quiet" onclick={() => void copy()}>{t(copied ? "md.copied" : "md.copy")}</button></span>
          <small>{t("readonly.docker_name")}</small>
        </li>
      {:else}
        <li>{t("readonly.computer_step")}</li>
      {/if}
      <li>{t("readonly.code_step")} <a href="/connexion">{t("readonly.code_link")}</a></li>
    </ol>
  </details>
</div>

<style>
  .read-only {
    display: flex;
    flex-direction: column;
    gap: var(--space-1);
    padding: var(--space-3);
    border: 1px solid var(--color-border-strong);
    border-radius: var(--radius-md);
    background: var(--color-warning-soft);
    font-size: var(--text-sm);
  }

  p {
    margin: 0;
  }

  summary {
    display: inline-flex;
    align-items: center;
    min-height: 2rem;
    font-weight: var(--weight-strong);
    text-decoration: underline;
    cursor: pointer;
  }

  ol {
    display: flex;
    flex-direction: column;
    gap: var(--space-2);
    margin: var(--space-1) 0 0;
    padding-left: var(--space-5);
  }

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

  small {
    color: var(--color-text-muted);
  }

  a {
    color: var(--color-text);
    font-weight: var(--weight-strong);
  }
</style>
