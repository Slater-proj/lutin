<script lang="ts">
  // A page the model wrote, running (ADR 0062). The frame has no origin, no session and sends nothing (web_app.creation_page); what it says comes by
  // message and is only ever shown as text.
  let { html, title, onsays }: { html: string; title: string; onsays: (kind: "error" | "blocked" | "says" | "escape", text: string) => void } = $props();

  let frame = $state<HTMLIFrameElement | null>(null);

  function onmessage(event: MessageEvent): void {
    if (!frame || event.source !== frame.contentWindow) return;
    const said = event.data as { lutin?: unknown; type?: unknown; text?: unknown } | null;
    if (said?.lutin !== "creation" || typeof said.text !== "string") return;
    if (said.type === "ready") frame.contentWindow?.postMessage({ html }, "*"); // the frame has no origin to name; nothing private is in it
    else if (said.type === "error" || said.type === "blocked" || said.type === "says" || said.type === "escape") onsays(said.type, said.text.slice(0, 500));
  }
</script>

<svelte:window {onmessage} />

{#key html}
  <iframe bind:this={frame} class="page" src="/app/creation.html" sandbox="allow-scripts" {title}></iframe>
{/key}

<style>
  .page {
    flex: 1;
    width: 100%;
    min-height: 0;
    border: 1px solid var(--color-border);
    border-radius: var(--radius-md);
    color-scheme: light;
    background: Canvas; /* what a browser draws under a page that names no colour */
  }
</style>
