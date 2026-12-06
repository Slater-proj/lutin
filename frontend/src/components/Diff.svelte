<script lang="ts">
  // The lines of a unified diff, the added ones and the removed ones tinted (the + and - signs say it too: the colour is never alone). It goes
  // inside the <pre> of the place that shows it, which keeps its own look. Nothing here interprets the text.
  import { diffLines } from "../lib/diff_lines";

  let { text }: { text: string } = $props();

  const lines = $derived(diffLines(text));
</script>

{#each lines as { line, kind }, index (index)}<span class={"line " + kind}>{line}{kind === "add" || kind === "del" ? "" : "\n"}</span>{/each}

<style>
  .line {
    display: inline;
  }

  .add,
  .del {
    display: block;
    margin: 0 calc(-1 * var(--space-3));
    padding: 0 var(--space-3);
  }

  .add {
    background: var(--color-diff-add);
  }

  .del {
    background: var(--color-diff-del);
  }

  .hunk,
  .head {
    color: var(--color-text-muted);
  }
</style>
