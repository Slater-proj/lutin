<script lang="ts">
  // What Lutin remembers: the memory centre once the data update M-4 is done, the notes of MEMOIRE.md until then.
  import { onMount } from "svelte";
  import Box from "./Box.svelte";
  import MemoryCentre from "./MemoryCentre.svelte";
  import MemoryNotes from "./MemoryNotes.svelte";
  import { api, ApiError } from "../lib/api";

  let centre = $state<boolean | null>(null);

  // any other failure is said by the memory centre, which reads the same list
  onMount(() => void api("GET", "/memories").then(() => (centre = true), (cause) => (centre = !(cause instanceof ApiError && cause.code === "memory_not_migrated"))));
</script>

{#if centre}<MemoryCentre />{:else if centre === false}<Box><MemoryNotes /></Box>{/if}
