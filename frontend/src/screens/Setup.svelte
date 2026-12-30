<script lang="ts">
  // The guide of the first launch: welcome, the engine (started or installed with a confirmation), the choice of a model (the guide of the Models screen), and the end.
  // Nothing is installed or downloaded without a click that says what it does and how big it is; the guide can be left at any step (the downloads go on without the page).
  import { seenInterval } from "../lib/seen_interval";
  import { onMount } from "svelte";
  import Devices from "../components/Devices.svelte";
  import DownloadRing from "../components/DownloadRing.svelte";
  import LutinFace from "../components/LutinFace.svelte";
  import LanguageChoice from "../components/LanguageChoice.svelte";
  import Essentials from "../components/Essentials.svelte";
  import EngineModels from "../components/EngineModels.svelte";
  import ModelGuide from "../components/ModelGuide.svelte";
  import type { ActivityItem } from "../lib/activity";
  import { may } from "../lib/rights.svelte";
  import Prepare from "../components/Prepare.svelte";
  import SpeedTest from "../components/SpeedTest.svelte";
  import { api, ApiError } from "../lib/api";
  import { formatBytes } from "../lib/format";
  import { language, t, type MessageKey } from "../lib/messages";
  import { after, currentEngine, engineStep, type EngineView, readEnginesAgain, STEPS, PREPARED, type Step, working } from "../lib/setup";
  import type { Models, Status } from "../lib/types";
  import { percent } from "../lib/format";
  import { WELCOME, welcomeStep, type WelcomeScreen } from "../lib/first_launch";
  import Icon from "../components/Icon.svelte";

  let { status, onfinished }: { status: Status | null; onfinished: () => void } = $props();

  const lang = language();
  let step = $state<Step>("welcome");
  let prepared = $state(false); // everything was done by « Prepare Lutin for me »
  const shownSteps = $derived(step === "prepare" || prepared ? PREPARED : STEPS);
  let engines = $state<EngineView[] | null>(null);
  let models = $state<Models | null>(null);
  let confirming = $state(false);
  let problem = $state("");
  let busy = $state(false);
  let alive = true;
  let screen = $state<WelcomeScreen>("here");
  let direction = $state<1 | -1>(1);
  let readOnceMore = false;
  let moved = false; // the first screen keeps the focus where the page put it; a screen reached afterwards gives it to its title

  function showScreen(next: WelcomeScreen): void {
    if (next === screen) return;
    direction = WELCOME.indexOf(next) > WELCOME.indexOf(screen) ? 1 : -1;
    moved = true;
    screen = next;
  }

  function takeFocus(heading: HTMLElement): void {
    if (moved) heading.focus();
  }

  function onWelcomeKey(event: KeyboardEvent): void {
    if (event.target instanceof HTMLInputElement || event.altKey || event.ctrlKey || event.metaKey) return; // the language is chosen with the arrows too
    const step = event.key === "ArrowRight" ? 1 : event.key === "ArrowLeft" ? -1 : 0;
    if (!step) return;
    event.preventDefault();
    showScreen(welcomeStep(screen, step));
  }

  const engine = $derived(engines ? currentEngine(engines) : undefined);
  const offer = $derived(engineStep(engine));
  const task = $derived(engine?.task ?? null);
  const downloads = $derived(models?.downloads ?? []);
  // The guide by use downloads through POST /models: Ollama, and llama.cpp which takes the same models without Ollama. Another engine lists its
  // own models (the part « Recommended » of the Models screen), and its downloads are tasks of the engine (`GET /in-progress`).
  const guided = $derived(!engine || engine.id === "ollama" || engine.id === "llamacpp");
  let engineDownloads = $state<ActivityItem[]>([]);
  const downloading = $derived(downloads.some((download) => download.state === "downloading") || engineDownloads.some((item) => item.state === "running"));
  const hasModel = $derived((models?.models.length ?? 0) > 0);

  function explain(cause: unknown): string {
    if (cause instanceof ApiError) return cause.message || (cause.code === "unreachable" ? t("error.unreachable") : t("error.generic", cause.code));
    return t("error.generic", String(cause));
  }

  async function guarded(action: () => Promise<void>): Promise<void> {
    try {
      problem = "";
      await action();
    } catch (cause) {
      problem = explain(cause);
    }
  }

  async function loadEngines(): Promise<void> {
    engines = (await api<{ engines: EngineView[] }>("GET", "/engines")).engines;
  }

  async function loadModels(): Promise<void> {
    const [answer, activity] = await Promise.all([api<Models>("GET", "/models"), api<{ items: ActivityItem[] }>("GET", "/in-progress").catch(() => null)]);
    models = answer;
    if (activity) engineDownloads = activity.items.filter((item) => item.kind === "engine" && item.action === "download");
  }

  // The model of the first launch becomes the one in use, as soon as its download starts (the old default named a model that may never be installed).
  async function choose(model: string): Promise<void> {
    await api("PATCH", "/settings", { model });
    await loadModels();
  }

  async function run(action: "install" | "start"): Promise<void> {
    if (!engine || busy) return;
    busy = true;
    await guarded(async () => {
      await api("POST", `/engines/${encodeURIComponent(engine.id)}/actions/${action}`, action === "install" ? { confirm: true } : {});
      confirming = false;
      await loadEngines();
    });
    busy = false;
  }

  async function retry(name: string): Promise<void> {
    await guarded(async () => {
      await api("POST", "/models", { name });
      await loadModels();
    });
  }

  async function finish(skipped: boolean): Promise<void> {
    await guarded(async () => {
      await api("POST", "/setup/complete", { skipped });
      onfinished();
    });
  }

  function go(next: Step): void {
    step = next;
    problem = "";
    confirming = false;
    prepared = next === "prepare" || (prepared && (next === "yours" || next === "done"));
    if (next === "engine") void guarded(loadEngines);
    if (next === "model" || next === "done") void guarded(loadModels);
  }

  onMount(() => {
    // While something installs or downloads, the state is read again every second; while the engine does not run, every
    // third second (it may still be starting, or be started by hand); otherwise it is left alone.
    let tick = 0;
    const timer = seenInterval(() => {
      if (!alive) return;
      tick += 1;
      if (step === "engine" && readEnginesAgain(engine, tick)) void loadEngines().catch(() => undefined);
      if ((step === "model" || step === "yours" || step === "done") && (downloading || readOnceMore)) {
        readOnceMore = downloading; // the list of the engine may name the new model a moment after its download says « done »: one more read
        void loadModels().catch(() => undefined);
      }
    }, 1000);
    return () => {
      alive = false;
      clearInterval(timer);
    };
  });
</script>

<div class="setup">
  <header>
    <img src="/logo.svg" alt="" width="40" height="40" />
    <p class="brand">Lutin</p>
    <ol class="steps" aria-label={t("setup.steps")}>
      {#each shownSteps as name, index (name)}
        <li aria-current={name === step ? "step" : undefined} class:past={shownSteps.indexOf(step) > index}>
          <span class="n" aria-hidden="true">{index + 1}</span><span class="label">{t(("setup.step." + name) as MessageKey)}</span>
        </li>
      {/each}
    </ol>
    {#if step === "welcome"}<button type="button" class="button quiet skip" onclick={() => finish(true)}>{t("setup.skip")}</button>{/if}
  </header>

  <main id="main" tabindex="-1" class:middle={step === "welcome" || step === "prepare" || step === "done"}>
    {#if problem}<p class="problem" role="alert">{problem}</p>{/if}

    {#if step === "welcome"}
      <!-- Three short screens (2.2 step 6.5): what Lutin is, what it never does without asking, what comes next. The arrows of the
           keyboard move between them (outside the choice of the language), each one enters with a short slide, and its title takes the focus. -->
      <!-- svelte-ignore a11y_no_noninteractive_element_interactions -->
      <div class="welcome" data-screen={screen} role="region" aria-roledescription={t("welcome.carousel")} aria-label={t("setup.welcome_title")} onkeydown={onWelcomeKey}>
        {#key screen}
          <div class="slide" class:back={direction < 0}>
            <div class={"picture " + screen} aria-hidden="true">
              {#if screen === "here"}
                <span class="halo"><Icon name="system" size={76} /><img src="/logo.svg" alt="" width="34" height="34" /></span>
              {:else if screen === "asks"}
                <span class="halo"><Icon name="chat" size={76} /><span class="yes-no"><span>{t("welcome.yes")}</span><span>{t("welcome.no")}</span></span></span>
              {:else}
                <span class="halo"><Icon name="models" size={76} /><span class="arrow"><Icon name="down" size={20} /></span></span>
              {/if}
            </div>
            {#if screen === "here"}
              <h1 tabindex="-1" use:takeFocus>{t("setup.welcome_title")}</h1>
              <p class="lead">{t("setup.welcome_body")}</p>
              <p class="promise">{t("setup.promise_local")}</p>
              <LanguageChoice />
            {:else if screen === "asks"}
              <h1 tabindex="-1" use:takeFocus>{t("welcome.asks_title")}</h1>
              <p class="lead">{t("setup.promise_ask")}</p>
              <p class="promise">{t("welcome.asks_body")}</p>
            {:else}
              <h1 tabindex="-1" use:takeFocus>{t("welcome.choose_title")}</h1>
              <p class="lead">{t("setup.promise_download")}</p>
              <p class="promise">{t("welcome.choose_body")}</p>
            {/if}
          </div>
        {/key}
        <div class="actions">
          <button type="button" class="button primary" onclick={() => go("prepare")}>{t("setup.prepare")}</button>
          {#if screen === "choose"}
            <button type="button" class="button" onclick={() => go("engine")}>{t("prepare.manual")}</button>
          {:else}
            <button type="button" class="button" onclick={() => showScreen(welcomeStep(screen, 1))}>{t("welcome.next")}</button>
          {/if}
        </div>
        <ol class="dots" aria-label={t("welcome.screens")}>
          {#each WELCOME as name, index (name)}
            <li><button type="button" class="dot" class:on={name === screen} aria-current={name === screen ? "step" : undefined} onclick={() => showScreen(name)}><span class="visually-hidden">{t("welcome.screen_n", index + 1, WELCOME.length)}</span></button></li>
          {/each}
        </ol>
      </div>
    {:else if step === "prepare"}
      <Prepare onready={() => go("yours")} onmanual={() => go("engine")} />
    {:else if step === "engine"}
      <section>
        <h1>{t("setup.engine_title")}</h1>
        <p class="lead">{t("setup.engine_body")}</p>
        {#if !engines}
          <p class="muted" aria-live="polite">{t("setup.engine_looking")}</p>
        {:else if engine}
          <div class="card" aria-live="polite">
            <p class="line"><strong>{engine.name}</strong> <span class={"state " + (engine.running ? "on" : "off")}>{engine.running ? t("setup.engine_running") : engine.installed ? t("setup.engine_stopped") : t("setup.engine_missing")}</span></p>
            {#if task && task.state === "running"}
              {@const share = percent(task.done, task.total)}
              <progress max="100" value={share ?? undefined} aria-label={engine.name}></progress>
              <p class="muted">{task.text}{share !== null ? " · " + t("percent", share) : ""}{task.total ? " · " + formatBytes(task.done, lang) + " / " + formatBytes(task.total, lang) : ""}</p>
            {:else if task && task.state === "failed"}
              <p class="error">{task.error}</p>
              <p class="muted">{t("setup.engine_by_hand")}</p>
            {/if}
            {#if offer === "start" && !working(engine)}
              <div class="actions"><button type="button" class="button primary" disabled={busy} onclick={() => run("start")}>{t("setup.engine_start", engine.name)}</button></div>
            {:else if offer === "install" && !working(engine)}
              {#if status?.offline}
                <p class="warn">{t("setup.engine_offline")}</p>
              {:else if confirming}
                <div class="confirm" role="group" aria-label={t("setup.engine_confirm_title", engine.name)}>
                  <p><strong>{t("setup.engine_confirm_title", engine.name)}</strong></p>
                  <p>{engine.actions.install.reason}</p>
                  <p class="muted">{t("setup.engine_confirm_note")}</p>
                  <div class="actions">
                    <button type="button" class="button primary" disabled={busy} onclick={() => run("install")}>{t("setup.engine_confirm_yes")}</button>
                    <button type="button" class="button" onclick={() => (confirming = false)}>{t("chat.cancel")}</button>
                  </div>
                </div>
              {:else}
                <p class="muted">{engine.actions.install.reason}</p>
                <div class="actions"><button type="button" class="button primary" onclick={() => (confirming = true)}>{t("setup.engine_install", engine.name)}</button></div>
              {/if}
            {:else if offer === "blocked" && !engine.running}
              <p class="warn">{t("setup.engine_blocked")}</p>
            {/if}
          </div>
        {/if}
        <div class="actions">
          <button type="button" class="button primary" onclick={() => go("model")} disabled={!engine?.running}>{t("setup.next")}</button>
          <button type="button" class="button quiet" onclick={() => go("model")}>{t("setup.engine_later")}</button>
        </div>
      </section>
    {:else if step === "model"}
      <section>
        <h1>{t("setup.model_title")}</h1>
        {#if guided}
          <p class="lead">{t("setup.model_body")}</p>
          <ModelGuide onstarted={(model) => void guarded(() => choose(model))} onuse={(model) => void guarded(async () => {
            await choose(model);
            go("yours");
          })} />
        {:else if engine}
          <p class="lead">{t("setup.model_engine", engine.name)}</p>
          <EngineModels engine={engine.id} engineName={engine.name} part="recommended" canConfigure={may()} onchanged={() => void guarded(loadModels)} onstarted={() => void guarded(loadModels)} />
          {#each engineDownloads.filter((item) => item.state !== "done") as item (item.id)}
            <p class={item.state === "failed" ? "problem" : "muted"} role="status">{item.name} · {item.text}{item.state === "running" && percent(item.done, item.total) !== null ? " · " + t("percent", percent(item.done, item.total)!) : ""}</p>
          {/each}
        {/if}
        {#if downloads.length}
          <ul class="downloads" aria-label={t("models.downloads")}>
            {#each downloads as download (download.name)}
              {@const share = percent(download.done_bytes, download.total_bytes)}
              <li>
                <span><strong>{download.name}</strong> <span class="muted">{t(("models.state_" + download.state) as "models.state_done")}{download.state === "downloading" && share !== null ? " · " + t("percent", share) : ""}</span></span>
                {#if download.state === "downloading"}<DownloadRing done={download.done_bytes} total={download.total_bytes} label={download.name} />{/if}
                {#if download.state === "failed"}
                  {#if download.text}<span class="problem">{download.text}</span>{/if}
                  <button type="button" class="button" onclick={() => retry(download.name)}>{t("setup.retry")}<span class="visually-hidden"> {download.name}</span></button>
                {/if}
              </li>
            {/each}
          </ul>
        {/if}
        <div class="actions">
          <button type="button" class="button primary" onclick={() => go("yours")}>{hasModel ? t("setup.next") : t("setup.model_later")}</button>
          <button type="button" class="button quiet" onclick={() => go("engine")}>{t("setup.back")}</button>
        </div>
      </section>
    {:else if step === "yours"}
      <section>
        <h1>{t("setup.yours_title")}</h1>
        <p class="lead">{t("setup.yours_body")}</p>
        <Essentials />
        <div class="actions">
          <button type="button" class="button primary" onclick={() => go("done")}>{t("setup.next")}</button>
          <button type="button" class="button quiet" onclick={() => go(prepared ? "prepare" : "model")}>{t("setup.back")}</button>
        </div>
      </section>
    {:else}
      <section>
        <span class="face"><LutinFace mood={hasModel ? "happy" : "idle"} size={88} /></span>
        <h1>{t("setup.done_title")}</h1>
        <p class="lead">{hasModel ? t("setup.done_ready") : downloading ? t("setup.done_downloading") : t("setup.done_no_model")}</p>
        {#if downloading}<p class="muted" aria-live="polite">{t("setup.done_goes_on")}</p>{/if}
        {#if hasModel && !downloading && engine?.id === "ollama"}<SpeedTest />{/if}
        <div class="actions"><button type="button" class="button primary" onclick={() => finish(false)}>{t("setup.open_chat")}</button></div>
        <div class="card"><Devices compact /></div>
      </section>
    {/if}
  </main>
</div>

<style>
  .setup {
    display: flex;
    flex-direction: column;
    gap: var(--space-5);
    min-height: 100%;
    padding: var(--space-5) var(--space-4) var(--space-6);
    position: relative; /* the texts hidden for the eyes inside are placed here and scroll with it, never by <main> (which would scroll too) */
    overflow-y: auto;
    background: var(--color-bg);
  }

  header {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: var(--space-3) var(--space-5);
    width: 100%;
    max-width: 46rem;
    margin: 0 auto;
  }

  .brand {
    font-size: var(--text-lg);
    font-weight: 700;
  }

  .steps {
    display: flex;
    flex-wrap: wrap;
    gap: var(--space-2) var(--space-4);
    margin: 0 0 0 auto;
    padding: 0;
    list-style: none;
    font-size: var(--text-sm);
    color: var(--color-text-muted);
  }

  .steps li {
    display: flex;
    align-items: center;
    gap: var(--space-2);
  }

  .n {
    display: inline-flex;
    align-items: center;
    justify-content: center;
    width: 1.6rem;
    height: 1.6rem;
    border: 1px solid var(--color-border-strong);
    border-radius: var(--radius-pill);
    font-size: var(--text-xs);
  }

  .steps li[aria-current="step"] {
    color: var(--color-text);
    font-weight: 650;
  }

  .steps li[aria-current="step"] .n {
    border-color: var(--color-accent);
    background: var(--color-accent);
    color: var(--color-on-accent);
  }

  .steps li.past .n {
    border-color: var(--color-accent);
    color: var(--color-accent-text);
  }

  main {
    width: 100%;
    max-width: 46rem;
    margin: 0 auto;
    outline: none;
  }

  /* a short screen is in the middle of the page; a long one (the lists of models) starts at the top */
  main.middle {
    margin-block: auto;
  }

  .skip {
    min-width: 0;
    border-color: transparent;
    color: var(--color-text-muted);
    font-weight: var(--weight-normal);
  }

  section {
    display: flex;
    flex-direction: column;
    gap: var(--space-4);
  }

  h1 {
    font-size: var(--text-xl);
    letter-spacing: -0.02em;
    line-height: 1.2;
  }

  .lead {
    font-size: var(--text-lg);
    line-height: 1.5;
  }

  .face {
    display: block;
    animation: welcome-in var(--motion-slow) var(--ease-spring) both;
  }

  .welcome {
    display: flex;
    flex-direction: column;
    align-items: center;
    gap: var(--space-5);
    overflow-x: clip; /* a screen slides in; the light around its picture is not cut */
    text-align: center;
  }

  .welcome .actions {
    justify-content: center;
  }

  .welcome .button {
    min-width: 11rem;
    min-height: 3rem;
  }

  .welcome :global(.language) {
    justify-content: center;
  }

  .welcome :global(.language legend) {
    margin-inline: auto;
  }

  .slide {
    display: flex;
    flex-direction: column;
    align-items: center;
    justify-content: center;
    gap: var(--space-4);
    max-width: 36rem;
    min-height: 27rem; /* the same on the three screens: the buttons under it stay where they are */
    text-wrap: balance;
    animation: welcome-in var(--motion-slow) var(--ease-standard) both;
  }

  .slide h1 {
    font-size: var(--text-2xl);
  }

  .slide.back {
    animation-name: welcome-back;
  }

  @keyframes welcome-in {
    from {
      opacity: 0;
      transform: translateX(calc(4 * var(--motion-rise)));
    }
  }

  @keyframes welcome-back {
    from {
      opacity: 0;
      transform: translateX(calc(-4 * var(--motion-rise)));
    }
  }

  .slide h1:focus {
    outline: none; /* given the focus so that a screen reader says the new screen; the dots and the slide show where the person is */
  }

  .picture {
    display: flex;
    margin-bottom: var(--space-2);
  }

  .halo {
    position: relative;
    display: grid;
    place-items: center;
    inline-size: 9rem;
    block-size: 9rem;
    border-radius: var(--radius-pill);
    background: radial-gradient(circle at 50% 35%, var(--color-accent-soft), color-mix(in oklab, var(--color-accent-soft) 55%, var(--color-bg)));
    box-shadow: 0 0 0 1px color-mix(in srgb, var(--color-accent) 25%, transparent), 0 0 4.5rem color-mix(in srgb, var(--color-accent) 22%, transparent);
    color: var(--color-accent);
  }

  .halo img {
    position: absolute;
    inset-block-start: 3rem;
  }

  .yes-no {
    position: absolute;
    inset-block-start: 3.55rem;
    display: flex;
    gap: var(--space-1);
    font-size: var(--text-xs);
    font-weight: var(--weight-strong);
  }

  .yes-no span {
    padding: 0 var(--space-1);
    border-radius: var(--radius-sm);
    background: var(--color-surface);
    color: var(--color-accent-text);
  }

  .yes-no span:first-child {
    background: var(--color-accent);
    color: var(--color-on-accent);
  }

  .arrow {
    position: absolute;
    inset-block-end: 0.4rem;
    inset-inline-end: 0.4rem;
    display: grid;
    place-items: center;
    inline-size: 2rem;
    block-size: 2rem;
    border-radius: var(--radius-pill);
    background: var(--color-accent);
    color: var(--color-on-accent);
  }

  .promise {
    color: var(--color-text-muted);
  }

  .dots {
    display: flex;
    gap: var(--space-1);
    margin: 0;
    padding: 0;
    list-style: none;
  }

  .dot {
    display: grid;
    place-items: center;
    inline-size: var(--target);
    block-size: var(--target);
    margin: 0 calc(-1 * var(--space-2));
    border: 0;
    background: none;
    cursor: pointer;
  }

  .dot::before {
    content: "";
    inline-size: 0.6rem;
    block-size: 0.6rem;
    border-radius: var(--radius-pill);
    background: var(--color-border-strong);
    transition: transform var(--motion-base) var(--ease-spring), background-color var(--motion-fast) var(--ease-standard);
  }

  .dot.on::before {
    background: var(--color-accent);
    transform: scale(1.35);
  }

  .muted {
    color: var(--color-text-muted);
    font-size: var(--text-sm);
  }

  .problem {
    padding: var(--space-2) var(--space-3);
    border: 1px solid var(--color-danger);
    border-radius: var(--radius-md);
    background: var(--color-danger-soft);
  }

  .warn {
    padding: var(--space-2) var(--space-3);
    border-radius: var(--radius-md);
    background: var(--color-warning-soft);
    font-size: var(--text-sm);
  }

  .error {
    color: var(--color-danger);
  }

  .card {
    display: flex;
    flex-direction: column;
    gap: var(--space-3);
    padding: var(--space-4);
    border: 1px solid var(--color-border);
    border-radius: var(--radius-lg);
    background: var(--color-surface);
  }

  .line {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: var(--space-3);
  }

  .state {
    padding: 0.1rem var(--space-3);
    border-radius: var(--radius-pill);
    font-size: var(--text-xs);
    font-weight: 650;
  }

  .state.on {
    background: var(--color-accent-soft);
    color: var(--color-accent-text);
  }

  .state.off {
    background: var(--color-warning-soft);
  }

  .confirm {
    display: flex;
    flex-direction: column;
    gap: var(--space-2);
    padding: var(--space-3) var(--space-4);
    border: 1px solid var(--color-accent);
    border-radius: var(--radius-md);
    background: var(--color-accent-soft);
  }

  progress {
    width: 100%;
    height: 0.6rem;
    accent-color: var(--color-accent);
  }

  .downloads {
    display: flex;
    flex-direction: column;
    gap: var(--space-2);
    margin: 0;
    padding: 0;
    list-style: none;
  }

  .downloads li {
    display: flex;
    flex-direction: column;
    gap: var(--space-1);
    padding: var(--space-3) var(--space-4);
    border: 1px solid var(--color-border);
    border-radius: var(--radius-lg);
    background: var(--color-surface);
  }

  .actions {
    display: flex;
    flex-wrap: wrap;
    gap: var(--space-2);
  }

  @media (max-width: 520px) {
    /* the logo says the name; the steps and « skip » stay on its line */
    .brand {
      position: absolute;
      width: 1px;
      height: 1px;
      overflow: hidden;
      clip-path: inset(50%);
    }

    .skip {
      padding-inline: 0;
    }

    .halo {
      zoom: 0.8;
    }

    .slide {
      min-height: 24rem;
      gap: var(--space-3);
    }

    .slide h1 {
      font-size: var(--text-xl);
    }

    .slide .lead {
      font-size: var(--text-md);
    }

    .welcome {
      gap: var(--space-4);
    }

    .welcome .button {
      min-width: 100%;
    }

    .welcome .actions {
      align-self: stretch;
    }

    /* The name of a step is hidden from the eyes but kept for screen readers (display: none would leave a bare number). */
    .steps .label {
      position: absolute;
      width: 1px;
      height: 1px;
      overflow: hidden;
      clip-path: inset(50%);
      white-space: nowrap;
    }
  }
</style>
