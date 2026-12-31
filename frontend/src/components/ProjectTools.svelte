<script lang="ts">
  // What a project may use (3.0): the skills of its folder and the connectors of this machine. Each is there unless it is set aside here; a skill or a
  // connector added later is used too. Setting one aside deletes nothing: the model is no longer shown it, and a call to the connector is refused.
  import { api, ApiError } from "../lib/api";
  import { t } from "../lib/messages";

  type Skill = { name: string; title: string; on: boolean };
  type Connector = { id: string; name: string; active: boolean; read_only: boolean; tools: number; on: boolean };
  type View = { skills: Skill[]; connectors: Connector[] };

  let { id, canConfigure }: { id: string; canConfigure: boolean } = $props();

  let view = $state<View | null>(null);
  let problem = $state("");
  let busy = $state(false);

  const url = (): string => `/projects/${encodeURIComponent(id)}/tools`;

  function fail(cause: unknown): void {
    problem = cause instanceof ApiError ? cause.message || t("error.generic", cause.code) : t("error.generic", String(cause));
  }

  $effect(() => {
    api<View>("GET", url()).then((answer) => void (view = answer), fail);
  });

  async function save(change: () => void): Promise<void> {
    if (!view || busy) return;
    change();
    busy = true;
    problem = "";
    try {
      view = await api<View>("PUT", url(), {
        skills_off: view.skills.filter((skill) => !skill.on).map((skill) => skill.name),
        connectors_off: view.connectors.filter((connector) => !connector.on).map((connector) => connector.id),
      });
    } catch (cause) {
      fail(cause);
      view = await api<View>("GET", url()).catch(() => view); // the switches say what is kept, not what was tried
    }
    busy = false;
  }

  function about(connector: Connector): string {
    if (!connector.active) return t("ptools.off_here");
    return (connector.tools === 1 ? t("ptools.tool_one") : t("ptools.tools", connector.tools)) + " · " + t(connector.read_only ? "ptools.read_only" : "ptools.read_write");
  }
</script>

<div class="project-tools">
  <p class="muted">{t("ptools.intro")}</p>
  {#if problem}<p class="problem" role="alert">{problem}</p>{/if}
  {#if view}
    <div class="sides">
      <section aria-labelledby="ptools-skills">
        <h3 id="ptools-skills">{t("ptools.skills")}</h3>
        <p class="muted">{t("ptools.skills_help")}</p>
        {#if view.skills.length}
          <ul>
            {#each view.skills as skill (skill.name)}
              <li>
                <label for={"ptools-skill-" + skill.name}><strong>{skill.title}</strong><span class="muted">{skill.name}</span></label>
                <input id={"ptools-skill-" + skill.name} type="checkbox" role="switch" checked={skill.on} disabled={!canConfigure || busy} onchange={(event) => save(() => (skill.on = event.currentTarget.checked))} />
              </li>
            {/each}
          </ul>
        {:else}
          <p class="empty">{t("ptools.no_skill")}</p>
        {/if}
        <div class="links"><a class="button quiet" href="#/extensions/skills">{t("ptools.write_skill")}</a><a class="button quiet" href="#/extensions/store">{t("ptools.find_skill")}</a></div>
      </section>
      <section aria-labelledby="ptools-connectors">
        <h3 id="ptools-connectors">{t("ptools.connectors")}</h3>
        <p class="muted">{t("ptools.connectors_help")}</p>
        {#if view.connectors.length}
          <ul>
            {#each view.connectors as connector (connector.id)}
              <li>
                <label for={"ptools-connector-" + connector.id}><strong>{connector.name}</strong><span class="muted">{about(connector)}</span></label>
                <input id={"ptools-connector-" + connector.id} type="checkbox" role="switch" checked={connector.on} disabled={!canConfigure || busy} onchange={(event) => save(() => (connector.on = event.currentTarget.checked))} />
              </li>
            {/each}
          </ul>
        {:else}
          <p class="empty">{t("ptools.no_connector")}</p>
        {/if}
        <div class="links"><a class="button quiet" href="#/extensions/connectors">{t("ptools.manage_connectors")}</a><a class="button quiet" href="#/extensions/store/connectors">{t("ptools.find_connector")}</a></div>
      </section>
    </div>
    {#if !canConfigure}<p class="muted">{t("devices.only_here")}</p>{/if}
  {:else if !problem}
    <p class="muted" role="status">{t("projects.reading")}</p>
  {/if}
</div>

<style>
  .project-tools,
  section {
    display: flex;
    flex-direction: column;
    gap: var(--space-3);
  }

  .sides {
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(min(100%, 22rem), 1fr));
    align-items: start;
    gap: var(--space-4);
  }

  section {
    padding: var(--space-4);
    border: 1px solid var(--color-border);
    border-radius: var(--radius-lg);
    background: var(--color-surface);
  }

  h3 {
    margin: 0;
    font-size: var(--text-md);
  }

  ul {
    margin: 0;
    padding: 0;
    list-style: none;
  }

  li {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: var(--space-3);
    min-height: var(--target);
    padding: var(--space-2) 0;
    border-top: 1px solid var(--color-border);
  }

  label {
    display: flex;
    flex: 1;
    flex-direction: column;
    min-width: 0;
    overflow-wrap: anywhere;
    cursor: pointer;
  }

  .muted {
    margin: 0;
    color: var(--color-text-muted);
    font-size: var(--text-sm);
  }

  .links {
    display: flex;
    flex-wrap: wrap;
    gap: var(--space-2);
  }

  .problem {
    margin: 0;
    padding: var(--space-2) var(--space-3);
    border: 1px solid var(--color-danger);
    border-radius: var(--radius-md);
    background: var(--color-danger-soft);
  }
</style>
