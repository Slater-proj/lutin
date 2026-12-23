<script lang="ts">
  // One send of the Log: what is known of it, then the exact text that left, its secrets already masked. Read as a conversation when it is one; the raw
  // text stays one click away.
  import { api } from "../lib/api";
  import { formatBytes } from "../lib/format";
  import { known, language, t, type MessageKey } from "../lib/messages";
  import { readable, type SendEntry } from "../lib/outbound";
  import { explainError } from "../lib/session_rights";
  import SidePanel from "./SidePanel.svelte";

  let { entry, onclose }: { entry: SendEntry; onclose: () => void } = $props();

  let text = $state("");
  let problem = $state("");
  let loading = $state(false);
  const said = $derived(text ? readable(text) : null);
  const roleOf = (role: string): string => (["system", "user", "assistant", "tool"].includes(role) ? t(("journal.role." + role) as MessageKey) : role);
  const facts = $derived(
    (
      [
        ["journal.when", new Date(entry.at).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "medium" })],
        ["journal.where", [t(`journal.place.${entry.place}`), entry.host].filter(Boolean).join(" · ")],
        ["journal.model", entry.model],
        ["journal.why", why(entry)],
        ["journal.project", entry.kind === "model" ? (entry.project ? entry.project_name || entry.project : t("journal.no_project")) : entry.project_name],
        ["journal.consent", entry.consent ? t(entry.consent === "paired" ? "journal.consent_paired" : "journal.consent_project") : ""],
        ["journal.removed", removed(entry)],
        ["journal.tokens", entry.tokens_in || entry.tokens_out ? t("journal.tokens_value", entry.tokens_in ?? 0, entry.tokens_out ?? 0) : ""],
        ["journal.seconds", entry.seconds ? t("journal.seconds_value", entry.seconds.toLocaleString()) : ""],
        ["journal.size", entry.bytes ? formatBytes(entry.bytes, language()) : ""],
      ] as [MessageKey, string | undefined][]
    ).filter((fact): fact is [MessageKey, string] => !!fact[1]),
  );

  $effect(() => {
    const id = entry.id;
    let current = true;
    text = "";
    problem = "";
    if (!entry.text) return;
    loading = true;
    api<{ text: string }>("GET", `/outbound/log/${encodeURIComponent(id)}/text`)
      .then((read) => {
        if (current) text = read.text;
      })
      .catch((cause: unknown) => {
        if (current) problem = explainError(cause);
      })
      .finally(() => {
        if (current) loading = false;
      });
    return () => {
      current = false;
    };
  });
</script>

<script lang="ts" module>
  /** What a send was for, in one line: the task for a model, the words sent for the rest. */
  export function why(entry: SendEntry): string {
    if (!entry.purpose) return entry.detail ?? "";
    return known("journal.purpose." + entry.purpose) ?? entry.purpose;
  }

  /** What was taken out before it left. */
  export function removed(entry: SendEntry): string {
    if (entry.masked) return t("journal.masked", entry.masked);
    return (entry.removed ?? []).join(", ");
  }
</script>

<SidePanel fixed name="send-panel" kind={t(`journal.kind.${entry.kind}`)} title={entry.service || t("journal.unnamed")} closeLabel={t("journal.close")} {onclose}>
  <dl>
    {#each facts as [key, value] (key)}<div><dt>{t(key)}</dt><dd>{value}</dd></div>{/each}
    {#if entry.sha256}<div><dt>{t("journal.fingerprint")}</dt><dd><code>{entry.sha256}</code></dd></div>{/if}
  </dl>
  {#if entry.conversation}<p><a href={"#/chat/" + entry.conversation}>{t("journal.open_conversation")}</a></p>{/if}
  {#if entry.kind === "model"}
    <h3>{t("journal.exact")}</h3>
    {#if loading}
      <p class="muted" role="status">{t("journal.loading")}</p>
    {:else if problem}
      <p class="problem" role="alert">{problem}</p>
    {:else if !entry.text}
      <p class="muted">{t("journal.text_gone")}</p>
    {:else}
      <p class="muted">{t("journal.exact_help")}</p>
      <!-- svelte-ignore a11y_no_noninteractive_tabindex -->
      <div class="sent" tabindex="0" role="region" aria-label={t("journal.exact")}>
        {#if said}
          {#each said as message, index (index)}
            <div class="message"><p class="role">{roleOf(message.role)}</p><p class="words">{message.text}</p></div>
          {/each}
          <details><summary>{t("journal.raw")}</summary><pre>{text}</pre></details>
        {:else}
          <pre>{text}</pre>
        {/if}
      </div>
    {/if}
  {/if}
</SidePanel>

<style>
  p,
  dl,
  h3 {
    margin: 0;
  }

  dl {
    display: flex;
    flex: none;
    flex-direction: column;
    gap: var(--space-1);
    font-size: var(--text-sm);
  }

  dl div {
    display: grid;
    grid-template-columns: 9rem minmax(0, 1fr);
    gap: var(--space-2);
  }

  dt,
  .muted {
    color: var(--color-text-muted);
  }

  .muted {
    font-size: var(--text-sm);
  }

  dd {
    margin: 0;
    overflow-wrap: anywhere;
  }

  h3 {
    margin-top: var(--space-2);
    font-size: var(--text-md);
  }

  .sent {
    position: relative; /* the texts inside scroll with it */
    display: flex;
    flex: 1;
    flex-direction: column;
    gap: var(--space-3);
    min-height: 8rem;
    padding: var(--space-3);
    overflow: auto;
    border-radius: var(--radius-md);
    background: var(--color-code-bg);
  }

  .role {
    color: var(--color-accent-text);
    font-size: var(--text-xs);
    font-weight: var(--weight-strong);
  }

  .words,
  pre {
    margin: 0;
    font-size: var(--text-sm);
    white-space: pre-wrap;
    overflow-wrap: anywhere;
  }

  pre {
    font-family: var(--font-mono);
  }

  .problem {
    padding: var(--space-2) var(--space-3);
    border: 1px solid var(--color-danger);
    border-radius: var(--radius-md);
    background: var(--color-danger-soft);
  }

  @media (max-width: 600px) {
    dl div {
      grid-template-columns: minmax(0, 1fr);
      gap: 0;
    }
  }
</style>
