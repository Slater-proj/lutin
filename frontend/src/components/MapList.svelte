<script lang="ts">
  // The map as a list (3.0): one row per element, sorted by a column, with the filters of the drawing. The arrow keys go from row to row, Enter opens
  // an element, a right click, Shift+F10 or the Menu key opens its menu.
  import { formatDay } from "../lib/format";
  import type { MapColumn, MapRow } from "../lib/map_items";
  import { asksMenu, placeAt, placeBeside, type MenuPlace } from "../lib/menu_place";
  import { language, t } from "../lib/messages";
  import type { MapNode } from "../lib/project_map";
  import MapMark from "./MapMark.svelte";

  let { rows, label, selected = "", column = $bindable(), descending = $bindable(), onopen, onmenu }: {
    rows: MapRow[];
    label: string;
    selected?: string;
    column: MapColumn;
    descending: boolean;
    onopen: (node: MapNode) => void;
    onmenu: (node: MapNode, place: MenuPlace) => void;
  } = $props();

  const COLUMNS = ["title", "kind", "links", "updated"] as const;

  function sort(by: MapColumn): void {
    if (column === by) descending = !descending;
    else [column, descending] = [by, by === "links" || by === "updated"]; // the most tied and the newest first
  }

  function onkeydown(event: KeyboardEvent, node: MapNode): void {
    const button = event.currentTarget as HTMLElement;
    if (asksMenu(event)) {
      event.preventDefault();
      onmenu(node, placeBeside(button));
      return;
    }
    const row = button.closest("tr");
    const next = event.key === "ArrowDown" ? row?.nextElementSibling : event.key === "ArrowUp" ? row?.previousElementSibling : null;
    if (!next) return;
    event.preventDefault();
    next.querySelector<HTMLElement>("button")?.focus();
  }
</script>

<div class="map-list">
  <table>
    <caption class="visually-hidden">{label}</caption>
    <thead>
      <tr>
        {#each COLUMNS as name (name)}
          <th scope="col" class={name} aria-sort={column === name ? (descending ? "descending" : "ascending") : undefined}>
            <button type="button" onclick={() => sort(name)}>{t(("maplist." + name) as "maplist.title")}<span aria-hidden="true">{column === name ? (descending ? "↓" : "↑") : ""}</span></button>
          </th>
        {/each}
      </tr>
    </thead>
    <tbody>
      {#each rows as row (row.node.id)}
        <tr data-id={row.node.id} data-level={row.node.level} class:chosen={row.node.id === selected} oncontextmenu={(event) => { event.preventDefault(); onmenu(row.node, placeAt(event, event.currentTarget.querySelector("button"))); }}>
          <th scope="row"><button type="button" aria-pressed={row.node.id === selected} onclick={() => onopen(row.node)} onkeydown={(event) => onkeydown(event, row.node)}>{row.node.title || row.node.id}</button></th>
          <td class="kind"><MapMark node={row.node} /></td>
          <td class="links">{row.links}</td>
          <td class="updated">{row.node.updated ? formatDay(row.node.updated, language()) : ""}</td>
        </tr>
      {/each}
    </tbody>
  </table>
</div>

<style>
  .map-list {
    position: relative;
    max-height: clamp(20rem, 62vh, 48rem);
    overflow: auto;
    border: 1px solid var(--color-border);
    border-radius: var(--radius-lg);
    background: var(--color-surface);
  }

  table {
    width: 100%;
    border-collapse: collapse;
  }

  thead th {
    position: sticky;
    top: 0;
    z-index: 1;
    padding: 0;
    border-bottom: 1px solid var(--color-border);
    background: var(--color-surface);
    text-align: left;
  }

  button {
    display: inline-flex;
    align-items: center;
    gap: var(--space-1);
    width: 100%;
    min-height: var(--target);
    padding: var(--space-1) var(--space-3);
    border: 0;
    background: none;
    color: inherit;
    font: inherit;
    text-align: left;
    cursor: pointer;
  }

  thead button {
    color: var(--color-text-muted);
    font-size: var(--text-xs);
    font-weight: var(--weight-strong);
  }

  button:focus-visible {
    outline-offset: -2px;
  }

  tbody th {
    max-width: 0;
    width: 60%;
    padding: 0;
    font-weight: var(--weight-normal);
    text-align: left;
  }

  tbody th button {
    display: block;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }

  td {
    padding: 0 var(--space-3);
    color: var(--color-text-muted);
    white-space: nowrap;
  }

  tbody tr + tr > * {
    border-top: 1px solid var(--color-border);
  }

  tbody tr:hover {
    background: var(--color-surface-raised);
  }

  tbody tr.chosen {
    background: var(--color-accent-soft);
  }

  .links {
    text-align: right;
    font-variant-numeric: tabular-nums;
  }

  thead .links button {
    justify-content: flex-end;
  }

  @media (max-width: 40rem) {
    .updated,
    .links {
      display: none;
    }
  }
</style>
