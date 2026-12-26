<script lang="ts">
  // What an element of the map is: its shape and colour in the drawing, and its name in words (the colour alone never says it).
  import { t } from "../lib/messages";
  import type { MapNode } from "../lib/project_map";

  let { node }: { node: Pick<MapNode, "level" | "decision"> } = $props();
  const past = $derived(node.decision !== undefined && node.decision.state !== "current");
</script>

<span class="kind" data-level={node.level} class:past><i aria-hidden="true"></i>{t(("projectmap.level_" + node.level) as "projectmap.level_topic")}{#if past}{" · "}{t(node.decision?.state === "revoked" ? "projectmap.revoked" : "projectmap.replaced")}{/if}</span>

<style>
  .kind {
    display: inline-flex;
    align-items: center;
    gap: var(--space-1);
    white-space: nowrap;
  }

  i {
    flex: none;
    width: 0.625rem;
    height: 0.625rem;
    border: 2px solid var(--color-border-strong);
    border-radius: var(--radius-pill);
  }

  [data-level="project"] i {
    border-color: var(--color-accent);
    background: var(--color-accent);
  }

  [data-level="topic"] i {
    border-color: var(--color-accent);
    background: var(--color-accent-soft);
  }

  [data-level="conversation"] i {
    border-color: var(--color-conversation);
  }

  [data-level="decision"] i {
    border-color: var(--color-decision);
    border-radius: 0;
    transform: rotate(45deg);
  }

  [data-level="file"] i {
    width: 0.5rem;
    border-color: var(--color-file);
    border-radius: 1px;
  }

  .past i {
    border-style: dashed;
    border-color: var(--color-text-muted);
  }
</style>
