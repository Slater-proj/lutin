<script lang="ts">
  // « Add a file from this PC » (Models › Installed, llama.cpp managed by Lutin): the person gives the path of a .gguf file, or of the folder of another
  // tool; Lutin reads the headers, says what each file is and whether it fits, then uses it where it is (or copies it, when asked). The page cannot
  // give the path of a file chosen in a browser window: it is typed or pasted.
  import { tick } from "svelte";
  import { api } from "../lib/api";
  import { explain } from "../lib/explain";
  import { formatBytes } from "../lib/format";
  import { language, t, type MessageKey } from "../lib/messages";
  import { FILES, firstChoice, usable, weight, type Found } from "../lib/model_files";
  import Icon from "./Icon.svelte";

  let { onchanged, onstarted }: { onchanged: () => void; onstarted: () => void } = $props();

  const uid = $props.id();
  const lang = language();
  let open = $state(false);
  let path = $state("");
  let found = $state<Found | null>(null);
  let chosen = $state<string[]>([]);
  let copy = $state(false);
  let busy = $state(false);
  let problem = $state("");
  let notice = $state("");
  let field = $state<HTMLInputElement | null>(null);

  async function toggle(): Promise<void> {
    open = !open;
    notice = "";
    await tick();
    if (open) field?.focus();
  }

  async function act(action: () => Promise<void>): Promise<void> {
    if (busy) return;
    busy = true;
    problem = "";
    notice = "";
    try {
      await action();
    } catch (cause) {
      problem = explain(cause);
    }
    busy = false;
  }

  const look = (): Promise<void> =>
    act(async () => {
      found = null;
      found = await api<Found>("POST", FILES + "/check", { path: path.trim() });
      chosen = firstChoice(found);
    });

  const add = (): Promise<void> =>
    act(async () => {
      const answer = await api<{ added: string[]; copying: boolean }>("POST", FILES, { paths: chosen, copy });
      notice = answer.copying ? t("mfile.copying") : t("mfile.added", answer.added.join(", "));
      found = null;
      path = "";
      open = false;
      if (answer.copying) onstarted();
      else onchanged();
    });
</script>

<section class="add-file" aria-label={t("mfile.open")}>
  <div><button type="button" class="button" aria-expanded={open} aria-controls={uid + "-form"} onclick={toggle}><Icon name="plus" size={16} />{t("mfile.open")}</button></div>
  <p class="notice" role="status">{notice}</p>
  {#if open}
    <div class="panel" id={uid + "-form"}>
      <p class="muted">{t("mfile.help")}</p>
      <form onsubmit={(event) => (event.preventDefault(), void look())}>
        <label>{t("mfile.path")}<input type="text" autocomplete="off" spellcheck="false" placeholder="D:/IA/Qwen3-8B-Q4_K_M.gguf" aria-describedby={uid + "-hint"} bind:value={path} bind:this={field} oninput={() => (found = null)} /></label>
        <button type="submit" class="button" class:primary={!found} disabled={busy || !path.trim()}>{t(busy && !found ? "mfile.looking" : "mfile.look")}</button>
      </form>
      <p class="muted" id={uid + "-hint"}>{t("mfile.path_help")}</p>
      {#if problem}<p class="problem" role="alert">{problem}</p>{/if}
      {#if found}
        {#if found.files.length === 0}<p role="status">{t("mfile.none")}</p>{/if}
        {#if found.more}<p class="muted">{t("mfile.more")}</p>{/if}
        {#if found.files.length}
          <fieldset>
            <legend>{t(found.folder ? "mfile.choose" : "mfile.found")}</legend>
            <ul>
              {#each found.files as file (file.path)}
                <li class:off={!usable(file)}>
                  <label class="check">
                    <input type="checkbox" value={file.path} bind:group={chosen} disabled={!usable(file)} />
                    <span class="what">
                      <strong>{file.name}</strong>
                      <span class="line muted">
                        {#if file.size_bytes}<span>{formatBytes(file.size_bytes, lang)}</span>{/if}
                        {#if file.quantization}<span>{file.quantization}</span>{/if}
                        {#if file.parts > 1}<span>{t("mfile.parts", file.parts)}</span>{/if}
                        {#if file.projector}<span>{t("mfile.sees")}</span>{/if}
                        {#if file.fit}<span class={"fit " + file.fit.level}>{t(("guide.fit." + file.fit.level) as MessageKey)}</span>{/if}
                      </span>
                      {#if file.problem}<span class="problem">{file.problem}</span>
                      {:else if file.listed_as}<span class="muted">{t("mfile.listed", file.listed_as)}</span>
                      {:else if file.fit?.text}<span class="muted">{file.fit.text}</span>{/if}
                    </span>
                  </label>
                </li>
              {/each}
            </ul>
          </fieldset>
        {/if}
        {#if found.files.some(usable)}
          <fieldset>
            <legend>{t("mfile.how")}</legend>
            <label class="check"><input type="radio" name={uid + "-how"} value={false} bind:group={copy} /><span>{t("mfile.in_place")} <span class="muted">{t("mfile.in_place_help")}</span></span></label>
            <label class="check"><input type="radio" name={uid + "-how"} value={true} bind:group={copy} /><span>{t("mfile.copy")} <span class="muted">{chosen.length ? t("mfile.copy_help", formatBytes(weight(found, chosen), lang)) : t("mfile.copy_help_none")}</span></span></label>
          </fieldset>
          {#if found.network && !copy}<p class="muted">{t("mfile.network")}</p>{/if}
          <div><button type="button" class="button primary" disabled={busy || !chosen.length} onclick={add}>{t(copy ? "mfile.do_copy" : "mfile.do_add", chosen.length)}</button></div>
        {/if}
      {/if}
    </div>
  {/if}
</section>

<style>
  .add-file,
  .panel,
  fieldset,
  ul {
    display: flex;
    flex-direction: column;
    gap: var(--space-2);
  }

  .panel {
    gap: var(--space-3);
    padding: var(--space-3) var(--space-4);
    border: 1px solid var(--color-border);
    border-radius: var(--radius-lg);
    background: var(--color-surface);
  }

  fieldset,
  ul,
  p {
    min-width: 0;
    margin: 0;
    padding: 0;
    border: 0;
    list-style: none;
  }

  legend {
    padding: 0;
    margin-bottom: var(--space-1);
    font-weight: 600;
  }

  form {
    display: flex;
    flex-wrap: wrap;
    align-items: flex-end;
    gap: var(--space-2);
  }

  form label {
    display: flex;
    flex: 1 1 16rem;
    flex-direction: column;
    gap: var(--space-1);
    min-width: 0;
  }

  .check {
    display: flex;
    align-items: flex-start;
    gap: var(--space-3);
    min-height: var(--target);
    padding: var(--space-2) 0;
  }

  .check input {
    flex: none;
    margin-top: 0.25em;
  }

  .what {
    display: flex;
    flex-direction: column;
    gap: var(--space-1);
    min-width: 0;
    overflow-wrap: anywhere;
  }

  .line {
    display: flex;
    flex-wrap: wrap;
    gap: var(--space-1) var(--space-3);
  }

  .muted {
    color: var(--color-text-muted);
    font-size: var(--text-sm);
    overflow-wrap: anywhere;
  }

  .fit {
    padding: 0 var(--space-2);
    border-radius: var(--radius-pill);
    background: var(--color-accent-soft);
    color: var(--color-accent-text);
    font-size: var(--text-xs);
    font-weight: 600;
  }

  .fit.tight {
    background: var(--color-warning-soft);
    color: var(--color-text);
  }

  .fit.too_big {
    background: var(--color-danger-soft);
    color: var(--color-danger);
  }

  .notice {
    color: var(--color-accent-text);
  }

  .notice:empty {
    display: none;
  }

  .problem {
    color: var(--color-danger);
    font-size: var(--text-sm);
  }
</style>
