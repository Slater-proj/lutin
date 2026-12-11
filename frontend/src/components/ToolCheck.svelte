<script module lang="ts">
  let made = 0; // each check has its own mask
</script>

<script lang="ts">
  // The mark of a tool that has finished (2.2 step 6.2): a check that draws itself once, left to right, when the tool finishes while the person
  // watches. Drawn by a mask that grows (only a transform moves), still when the answer is stored or the motion reduced.
  let { draw = false }: { draw?: boolean } = $props();
  const mask = "tool-check-" + (made += 1);
</script>

<svg class="check" class:draw viewBox="0 0 16 16" width="14" height="14" aria-hidden="true" focusable="false">
  <mask id={mask} maskUnits="userSpaceOnUse" x="0" y="0" width="16" height="16">
    <rect class="wipe" x="0" y="0" width="16" height="16" fill="white" />
  </mask>
  <path d="M3 8.5l3.2 3.2L13 4.8" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" mask={"url(#" + mask + ")"} />
</svg>

<style>
  .check {
    flex: none;
    color: var(--color-accent);
    vertical-align: -2px;
  }

  .draw .wipe {
    transform-box: fill-box;
    transform-origin: left center;
    animation: wipe var(--motion-slow) var(--ease-standard) both;
  }

  @keyframes wipe {
    from {
      transform: scaleX(0);
    }
  }
</style>
