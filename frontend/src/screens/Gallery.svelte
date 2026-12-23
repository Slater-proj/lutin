<script lang="ts">
  // The gallery of the design system (ADR 0058, step A.2), at #/gallery: every token and shared piece on one page, for whoever draws a screen, and for the
  // browser test that checks their contrast in both themes. No menu leads to it and its words are for developers: they are in English only.
  import Icon, { ICON_NAMES } from "../components/Icon.svelte";
  import LutinFace, { type Mood } from "../components/LutinFace.svelte";
  import Menu from "../components/Menu.svelte";
  import Screen from "../components/Screen.svelte";

  const SURFACES = ["bg", "surface", "surface-raised", "accent-soft", "danger-soft", "warning-soft", "waiting-soft", "code-bg"];
  const INKS = ["text", "text-muted", "accent-text", "danger", "waiting"];
  const KINDS = ["conversation", "file", "decision", "memory", "agent", "automation"];
  const PLACES = ["vram", "ram", "ssd"];
  const SIZES = ["2xs", "xs", "sm", "md", "lg", "xl", "2xl"];
  const MOODS: Mood[] = ["idle", "thinking", "happy", "worried", "sad", "angry", "sleep"];
</script>

<Screen name="gallery" title="Design system" intro="The tokens of styles/tokens.css and the shared pieces. A screen uses these and nothing else.">
  <section aria-labelledby="gallery-inks">
    <h2 id="gallery-inks">Text on surfaces</h2>
    <div class="grid">
      {#each SURFACES as surface (surface)}
        <div class={"swatch on-" + surface}>
          <strong>{surface}</strong>
          {#each INKS as ink (ink)}<span class={"ink-" + ink}>{ink}</span>{/each}
        </div>
      {/each}
    </div>
  </section>

  <section aria-labelledby="gallery-kinds">
    <h2 id="gallery-kinds">Kinds of things, places of a model</h2>
    <ul class="row">
      {#each [...KINDS, ...PLACES] as kind (kind)}<li class={"kind ink-" + kind}><i aria-hidden="true"></i>{kind}</li>{/each}
    </ul>
  </section>

  <section aria-labelledby="gallery-type">
    <h2 id="gallery-type">Type</h2>
    {#each SIZES as size (size)}<p class={"size-" + size}>{size} · Portez ce vieux whisky 0123456789</p>{/each}
    <p><code>Geist Mono · const answer = await api("GET", "/status");</code></p>
  </section>

  <section aria-labelledby="gallery-controls">
    <h2 id="gallery-controls">Controls</h2>
    <div class="row">
      <button type="button" class="button primary">Primary</button>
      <button type="button" class="button">Plain</button>
      <button type="button" class="button quiet">Quiet</button>
      <button type="button" class="button danger">Danger</button>
      <button type="button" class="button" disabled>Disabled</button>
      <Menu label="Open the menu" triggerClass="button" lines={[{ heading: "A heading" }, { label: "Chosen", checked: true }, { label: "With a hint", icon: "file", hint: "what it does" }, { separator: true }, { label: "Delete", icon: "trash", danger: true }]}>
        {#snippet trigger()}Open the menu{/snippet}
      </Menu>
      <label>Field <input type="text" placeholder="Type here" /></label>
    </div>
    <p class="empty">An empty list says what to do next.</p>
  </section>

  <section aria-labelledby="gallery-icons">
    <h2 id="gallery-icons">Icons</h2>
    <ul class="row icons">{#each ICON_NAMES as name (name)}<li><Icon {name} />{name}</li>{/each}</ul>
  </section>

  <section aria-labelledby="gallery-faces">
    <h2 id="gallery-faces">Lutin</h2>
    <ul class="row icons">{#each MOODS as mood (mood)}<li><LutinFace {mood} size={64} tile />{mood}</li>{/each}</ul>
  </section>
</Screen>

<style>
  section {
    display: flex;
    flex-direction: column;
    gap: var(--space-3);
  }

  h2 {
    font-size: var(--text-lg);
  }

  .grid {
    display: grid;
    grid-template-columns: repeat(auto-fill, minmax(11rem, 1fr));
    gap: var(--space-3);
  }

  .swatch {
    display: flex;
    flex-direction: column;
    gap: var(--space-1);
    padding: var(--space-3);
    border: 1px solid var(--color-border);
    border-radius: var(--radius-lg);
  }

  .row {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: var(--space-3);
    margin: 0;
    padding: 0;
    list-style: none;
  }

  .icons li {
    display: flex;
    flex-direction: column;
    align-items: center;
    gap: var(--space-1);
    width: 6rem;
    color: var(--color-text-muted);
    font-size: var(--text-xs);
  }

  .kind {
    display: inline-flex;
    align-items: center;
    gap: var(--space-2);
    font-weight: var(--weight-strong);
  }

  .kind i {
    width: 10px;
    height: 10px;
    border-radius: 3px;
    background: currentColor;
  }

  .on-bg {
    background: var(--color-bg);
  }

  .on-surface {
    background: var(--color-surface);
  }

  .on-surface-raised {
    background: var(--color-surface-raised);
  }

  .on-accent-soft {
    background: var(--color-accent-soft);
  }

  .on-danger-soft {
    background: var(--color-danger-soft);
  }

  .on-warning-soft {
    background: var(--color-warning-soft);
  }

  .on-waiting-soft {
    background: var(--color-waiting-soft);
  }

  .on-code-bg {
    background: var(--color-code-bg);
  }

  .ink-text {
    color: var(--color-text);
  }

  .ink-text-muted {
    color: var(--color-text-muted);
  }

  .ink-accent-text {
    color: var(--color-accent-text);
  }

  .ink-danger {
    color: var(--color-danger);
  }

  .ink-waiting {
    color: var(--color-waiting);
  }

  .ink-conversation {
    color: var(--color-conversation);
  }

  .ink-file {
    color: var(--color-file);
  }

  .ink-decision {
    color: var(--color-decision);
  }

  .ink-memory {
    color: var(--color-memory);
  }

  .ink-agent {
    color: var(--color-agent);
  }

  .ink-automation {
    color: var(--color-automation);
  }

  .ink-vram {
    color: var(--color-vram);
  }

  .ink-ram {
    color: var(--color-ram);
  }

  .ink-ssd {
    color: var(--color-ssd);
  }

  .size-2xs {
    font-size: var(--text-2xs);
  }

  .size-xs {
    font-size: var(--text-xs);
  }

  .size-sm {
    font-size: var(--text-sm);
  }

  .size-md {
    font-size: var(--text-md);
  }

  .size-lg {
    font-size: var(--text-lg);
  }

  .size-xl {
    font-size: var(--text-xl);
  }

  .size-2xl {
    font-size: var(--text-2xl);
  }
</style>
