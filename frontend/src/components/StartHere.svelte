<script lang="ts">
  // What can be started from a page that gathers what runs: one tile per kind of work, with the place where it is written. It says what each is for, so
  // that a page with nothing on it is a beginning, not a list of « none ».
  import type { IconName } from "./Icon.svelte";
  import Icon from "./Icon.svelte";

  let { title, items }: {
    title: string;
    items: readonly { icon: IconName; name: string; help: string; href: string }[];
  } = $props();
  const id = $props.id();
</script>

<section class="start" aria-labelledby={id}>
  <h3 {id}>{title}</h3>
  <ul>
    {#each items as item (item.href)}
      <li>
        <a href={item.href}>
          <span class="mark"><Icon name={item.icon} size={18} /></span>
          <strong>{item.name}</strong>
          <span class="help">{item.help}</span>
        </a>
      </li>
    {/each}
  </ul>
</section>

<style>
  .start {
    margin-top: var(--space-3);
  }

  h3 {
    margin: 0 0 var(--space-2);
    font-size: var(--text-md);
  }

  ul {
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(min(100%, 14rem), 1fr));
    gap: var(--space-3);
    margin: 0;
    padding: 0;
    list-style: none;
  }

  a {
    display: grid;
    grid-template-columns: auto 1fr;
    align-items: center;
    align-content: start;
    gap: var(--space-2) var(--space-3);
    height: 100%;
    padding: var(--space-4);
    border: 1px solid var(--color-border);
    border-radius: var(--radius-lg);
    background: var(--color-surface);
    color: var(--color-text);
    text-decoration: none;
    transition: border-color var(--motion-fast), background-color var(--motion-fast);
  }

  a:hover {
    border-color: var(--color-accent);
    background: var(--color-surface-raised);
  }

  .mark {
    display: grid;
    place-items: center;
    width: 2rem;
    height: 2rem;
    border-radius: var(--radius-md);
    background: var(--color-accent-soft);
    color: var(--color-accent-text);
  }

  .help {
    grid-column: 1 / -1;
    color: var(--color-text-muted);
    font-size: var(--text-sm);
  }
</style>
