<script lang="ts">
  // A deep research in the thread (ADR 0063): the plan to agree on, then what is read, written and checked as it happens, and what to do when it stops.
  // The report itself is a creation, opened beside once it is written.
  import { untrack } from "svelte";
  import { api, ApiError } from "../lib/api";
  import { t, type MessageKey } from "../lib/messages";
  import { DEPTHS, duration, progress, running, sites, stepOf, STEPS, type Research } from "../lib/research";
  import { explainError } from "../lib/session_rights";
  import Icon from "./Icon.svelte";

  let { research = $bindable(), readOnly = false, ondone }: { research: Research; readOnly?: boolean; ondone: (creation: string) => void } = $props();

  type Line = { question: string; query: string };
  let plan = $state<Line[]>([]);
  let busy = $state(false);
  let problem = $state("");
  const path = $derived("/research/" + research.id);
  const works = $derived(running(research.state));
  const step = $derived(stepOf(research));
  const share = $derived(progress(research));
  const read = $derived(sites(research.pages));

  $effect(() => {
    if (research.state === "plan") {
      const parts = research.parts;
      untrack(() => (plan = parts.map(({ question, query }) => ({ question, query }))));
    }
  });

  // Asked again every second while the machine works on it.
  $effect(() => {
    if (!works) return;
    const asked = path;
    let current = true;
    let timer: ReturnType<typeof setTimeout> | undefined;
    const again = (): void => {
      timer = setTimeout(async () => {
        try {
          const found = await api<Research>("GET", asked);
          if (!current) return;
          problem = "";
          if (found.state === "done") return ondone(found.creation);
          research = found;
        } catch (cause) {
          if (current) problem = explainError(cause);
        }
        if (current) again();
      }, 1000);
    };
    again();
    return () => {
      current = false;
      clearTimeout(timer);
    };
  });

  async function act(action: string, extra: Record<string, unknown> = {}): Promise<boolean> {
    if (busy) return false;
    busy = true;
    problem = "";
    const asked = research.id;
    const its = path;
    try {
      const now = await api<Research>("PATCH", its, { action, ...extra });
      if (research?.id !== asked) return false; // another conversation was opened meanwhile: its own research stays
      research = now;
      return true;
    } catch (cause) {
      if (research?.id !== asked) return false;
      problem = explainError(cause);
      if (cause instanceof ApiError && cause.code === "wrong_state") {
        const now = await api<Research>("GET", its).catch(() => null);
        if (now && research?.id === asked) research = now;
      }
      return false;
    } finally {
      busy = false;
    }
  }

  async function close(): Promise<void> {
    if (await act("close")) ondone("");
  }

  const begin = (): Promise<boolean> => act("start", { parts: plan.filter((line) => line.question.trim()).map((line) => ({ question: line.question.trim(), query: line.query })) });

  function pagesOf(at: number): string {
    const count = research.pages.filter((page) => page.part === at).length;
    return count > 1 ? t("research.part_pages", count) : t(count ? "research.part_one_page" : "research.part_no_page");
  }

  function edit(at: number, question: string): void {
    plan[at] = { question, query: question === research.parts[at]?.question ? research.parts[at].query : "" }; // other words: the search follows them
  }
</script>

<section class="research" class:works aria-labelledby="research-title" data-state={research.state}>
  <header>
    <span class="mark" aria-hidden="true"><Icon name="research" size={20} /></span>
    <div class="names">
      <p class="kind">{t("research.name")}{research.state !== "planning" && research.state !== "plan" ? " · " + duration(research.seconds) : ""}</p>
      <h2 id="research-title">{research.state === "planning" || research.state === "plan" ? research.question : research.title}</h2>
    </div>
    {#if !works && !readOnly}<button type="button" class="quiet" title={t("research.close")} onclick={() => void close()}><Icon name="close" size={18} /><span class="visually-hidden">{t("research.close")}</span></button>{/if}
  </header>

  {#if research.state === "planning"}
    <p class="now" role="status"><span class="beat" aria-hidden="true"><i></i><i></i><i></i></span>{t("research.planning")}</p>
    {#if !readOnly}<div class="actions"><button type="button" class="button" disabled={busy} onclick={() => void act("stop")}>{t("chat.stop")}</button></div>{/if}
  {:else if research.state === "plan"}
    <p class="help">{t("research.plan_help", DEPTHS[research.depth].pages, DEPTHS[research.depth].minutes)}</p>
    <ol class="plan">
      {#each plan as line, at (at)}
        <li>
          <textarea rows="1" maxlength="300" value={line.question} disabled={readOnly} aria-label={t("research.part", at + 1)} oninput={(event) => edit(at, event.currentTarget.value)}></textarea>
          {#if !readOnly && plan.length > 1}<button type="button" class="quiet" title={t("research.part_remove", at + 1)} onclick={() => (plan = plan.filter((_, i) => i !== at))}><Icon name="close" size={16} /><span class="visually-hidden">{t("research.part_remove", at + 1)}</span></button>{/if}
        </li>
      {/each}
    </ol>
    {#if !readOnly}
      <div class="actions">
        <button type="button" class="button primary" disabled={busy || !plan.some((line) => line.question.trim())} onclick={() => void begin()}><Icon name="research" size={18} />{t("research.start")}</button>
        {#if plan.length < 7}<button type="button" class="button" onclick={() => (plan = [...plan, { question: "", query: "" }])}><Icon name="plus" size={18} />{t("research.part_add")}</button>{/if}
      </div>
    {/if}
  {:else}
    <ol class="steps">
      {#each STEPS as name, at (name)}
        <li class:past={at < step} class:here={at === step} aria-current={at === step ? "step" : undefined}><span class="dot" aria-hidden="true">{#if at < step}<Icon name="check" size={14} />{:else}{at + 1}{/if}</span>{t(`research.step_${name}`)}</li>
      {/each}
    </ol>
    <div class="bar" role="progressbar" aria-label={t("research.progress")} aria-valuemin={0} aria-valuemax={100} aria-valuenow={Math.round(share * 100)}><span style:transform={`scaleX(${share})`}></span></div>

    {#if works}
      <p class="now" role="status"><span class="beat" aria-hidden="true"><i></i><i></i><i></i></span><span>{t(`research.now_${research.state}` as MessageKey)}{#if research.now}<strong>{research.now}</strong>{/if}</span></p>
      {#if research.preview}<p class="preview" aria-hidden="true">{research.preview}</p>{/if}
    {:else}
      <p class="now still" role="status">
        {#if research.state === "failed"}<span><strong>{t("research.failed")}</strong> {research.error}</span>{:else}{t(research.why === "restart" ? "research.paused_restart" : research.state === "paused" ? "research.paused" : "research.stopped")}{/if}
      </p>
    {/if}

    <ul class="parts">
      {#each research.parts as part, at (at)}
        {@const reading = works && !part.read && research.parts.findIndex((one) => !one.read) === at}
        {@const doubts = part.checks.filter((check) => check.verdict === "to_check").length}
        <li class:reading>
          <span class="state" class:ok={part.written} class:half={part.read && !part.written} aria-hidden="true">{#if part.written}<Icon name="check" size={14} />{/if}</span>
          <span class="question">{part.question}</span>
          <span class="count">{part.checked && part.checks.length ? t(doubts ? "research.part_doubts" : "research.part_checked", part.checks.length, doubts) : part.written ? t("research.part_written") : pagesOf(at)}</span>
        </li>
      {/each}
    </ul>

    {#if read.length}
      <ul class="sites" aria-label={t("research.sites", research.pages.length)}>
        {#each read.slice(0, 12) as one (one.site)}<li><span class="initial" aria-hidden="true">{one.site[0]?.toUpperCase()}</span>{one.site}{#if one.count > 1}<small>×{one.count}</small>{/if}</li>{/each}
        {#if read.length > 12}<li class="more">{t("research.more_sites", read.length - 12)}</li>{/if}
      </ul>
    {/if}

    {#if !readOnly}
      <div class="actions">
        {#if works}
          <button type="button" class="button" disabled={busy} onclick={() => void act("pause")}><Icon name="pause" size={16} />{t("research.pause")}</button>
          {#if research.state === "searching" && research.pages.length}<button type="button" class="button" disabled={busy} onclick={() => void act("finish")}><Icon name="write" size={16} />{t("research.finish")}</button>{/if}
        {:else}
          <button type="button" class="button primary" disabled={busy} onclick={() => void act("resume")}><Icon name="play" size={16} />{t(research.state === "failed" ? "research.retry" : "research.resume")}</button>
          {#if step === 0 && research.pages.length}<button type="button" class="button" disabled={busy} onclick={() => void act("finish")}><Icon name="write" size={16} />{t("research.finish")}</button>{/if}
        {/if}
      </div>
    {/if}
  {/if}
  {#if problem}<p class="problem" role="alert">{problem}</p>{/if}
</section>

<style>
  .research {
    display: flex;
    flex-direction: column;
    gap: var(--space-3);
    width: calc(100% - 2 * var(--space-4));
    max-width: calc(var(--chat-width) - 2 * var(--space-4));
    margin: var(--space-4) auto;
    padding: var(--space-4);
    border: 1px solid var(--color-border);
    border-radius: var(--radius-lg);
    background: linear-gradient(160deg, var(--color-accent-soft), var(--color-surface) 9rem);
    box-shadow: var(--shadow-1);
    animation: card-in var(--motion-slow) var(--ease-standard);
  }

  .research.works {
    border-color: var(--color-accent);
  }

  @keyframes card-in {
    from {
      opacity: 0;
      transform: translateY(calc(2 * var(--motion-rise)));
    }
  }

  p,
  ol,
  ul {
    margin: 0;
    padding: 0;
    list-style: none;
  }

  header {
    display: flex;
    align-items: flex-start;
    gap: var(--space-3);
  }

  .mark {
    display: inline-flex;
    flex: none;
    align-items: center;
    justify-content: center;
    width: 2.5rem;
    height: 2.5rem;
    border-radius: var(--radius-md);
    background: var(--color-accent);
    color: var(--color-on-accent);
  }

  .names {
    flex: 1;
    min-width: 0;
  }

  .kind {
    color: var(--color-accent-text);
    font-size: var(--text-xs);
    font-variant-numeric: tabular-nums;
    font-weight: var(--weight-strong);
  }

  h2 {
    margin: 0;
    font-size: var(--text-lg);
    line-height: var(--line-tight);
    letter-spacing: var(--tracking-tight);
    overflow-wrap: anywhere;
  }

  .help,
  .count {
    color: var(--color-text-muted);
    font-size: var(--text-sm);
  }

  .quiet {
    display: inline-flex;
    flex: none;
    align-items: center;
    justify-content: center;
    width: var(--target);
    height: var(--target);
    border: 0;
    border-radius: var(--radius-pill);
    background: none;
    color: var(--color-text-muted);
    cursor: pointer;
  }

  .quiet:hover {
    background: var(--color-surface-raised);
    color: var(--color-text);
  }

  .plan {
    display: flex;
    flex-direction: column;
    gap: var(--space-2);
    counter-reset: part;
  }

  .plan li {
    display: flex;
    align-items: center;
    gap: var(--space-2);
    counter-increment: part;
  }

  .plan li::before {
    flex: none;
    width: 1.75rem;
    border-radius: var(--radius-pill);
    background: var(--color-accent-soft);
    color: var(--color-accent-text);
    font-size: var(--text-sm);
    font-weight: var(--weight-strong);
    line-height: 1.75rem;
    text-align: center;
    content: counter(part);
  }

  .plan textarea {
    flex: 1;
    min-width: 0;
    min-height: var(--target);
    padding: 0.6rem var(--space-3);
    line-height: 1.4;
    resize: none;
    field-sizing: content; /* a long question is read whole */
    border: 1px solid var(--color-border-strong);
    border-radius: var(--radius-md);
    background: var(--color-surface);
    color: var(--color-text);
    font: inherit;
  }

  .actions {
    display: flex;
    flex-wrap: wrap;
    gap: var(--space-2);
  }

  .steps {
    display: flex;
    flex-wrap: wrap;
    gap: var(--space-2) var(--space-5);
    color: var(--color-text-muted);
    font-size: var(--text-sm);
  }

  .steps li {
    display: flex;
    align-items: center;
    gap: var(--space-2);
  }

  .steps .here {
    color: var(--color-text);
    font-weight: var(--weight-strong);
  }

  .dot {
    display: inline-flex;
    align-items: center;
    justify-content: center;
    width: 1.5rem;
    height: 1.5rem;
    border: 1px solid var(--color-border-strong);
    border-radius: 50%;
    font-size: var(--text-xs);
  }

  .here .dot,
  .past .dot {
    border-color: var(--color-accent);
    background: var(--color-accent);
    color: var(--color-on-accent);
  }

  .bar {
    height: 0.4rem;
    overflow: hidden;
    border-radius: var(--radius-pill);
    background: var(--color-surface-raised);
  }

  .bar span {
    display: block;
    height: 100%;
    border-radius: var(--radius-pill);
    background: var(--color-accent);
    transform-origin: 0 50%;
    transition: transform var(--motion-slow) var(--ease-standard);
  }

  .now {
    display: flex;
    align-items: baseline;
    gap: var(--space-2);
    overflow-wrap: anywhere;
  }

  .now strong {
    margin-left: 0.35em;
  }

  .now.still strong {
    margin: 0 0.35em 0 0;
  }

  .beat {
    display: inline-flex;
    flex: none;
    gap: 3px;
  }

  .beat i {
    width: 0.4rem;
    height: 0.4rem;
    border-radius: 50%;
    background: var(--color-accent);
    animation: beat var(--motion-working) var(--ease-standard) infinite alternate;
  }

  .beat i:nth-child(2) {
    animation-delay: var(--motion-stagger);
  }

  .beat i:nth-child(3) {
    animation-delay: calc(2 * var(--motion-stagger));
  }

  @keyframes beat {
    from {
      opacity: 0.25;
    }
  }

  /* The end of what is being written: a glimpse, faded at its start. */
  .preview {
    display: flex;
    flex-direction: column;
    justify-content: flex-end;
    max-height: 4.8em;
    overflow: hidden;
    color: var(--color-text-muted);
    font-size: var(--text-sm);
    line-height: 1.6;
    mask-image: linear-gradient(transparent, black 70%);
  }

  .parts {
    display: flex;
    flex-direction: column;
    gap: var(--space-1);
  }

  .parts li {
    display: flex;
    align-items: baseline;
    gap: var(--space-2);
    padding: var(--space-1) var(--space-2);
    border-radius: var(--radius-md);
  }

  .parts .reading {
    background: var(--color-accent-soft);
  }

  .parts .reading .count {
    color: var(--color-text);
  }

  .question {
    flex: 1;
    min-width: 0;
    overflow-wrap: anywhere;
  }

  .count {
    flex: none;
    font-variant-numeric: tabular-nums;
  }

  .state {
    display: inline-flex;
    flex: none;
    align-self: flex-start;
    align-items: center;
    justify-content: center;
    width: 1.1rem;
    height: 1.1rem;
    margin-top: 0.2rem;
    border: 1.5px solid var(--color-border-strong);
    border-radius: 50%;
  }

  .state.half {
    border-color: var(--color-accent);
    background: linear-gradient(90deg, var(--color-accent) 50%, transparent 50%);
  }

  .state.ok {
    border-color: var(--color-accent);
    background: var(--color-accent);
    color: var(--color-on-accent);
  }

  .sites {
    display: flex;
    flex-wrap: wrap;
    gap: var(--space-1);
  }

  .sites li {
    display: inline-flex;
    align-items: center;
    gap: var(--space-1);
    padding: 2px var(--space-2) 2px 2px;
    border: 1px solid var(--color-border);
    border-radius: var(--radius-pill);
    background: var(--color-surface);
    font-size: var(--text-xs);
    animation: site-in var(--motion-base) var(--ease-standard);
  }

  .sites .more {
    padding-left: var(--space-2);
    color: var(--color-text-muted);
  }

  .sites small {
    color: var(--color-text-muted);
  }

  @keyframes site-in {
    from {
      opacity: 0;
      transform: scale(0.9);
    }
  }

  .initial {
    width: 1.35rem;
    border-radius: 50%;
    background: var(--color-accent-soft);
    color: var(--color-accent-text);
    font-weight: var(--weight-strong);
    line-height: 1.35rem;
    text-align: center;
  }

  .problem {
    color: var(--color-danger);
    font-size: var(--text-sm);
  }

  @media (max-width: 600px) {
    .research {
      width: calc(100% - 2 * var(--space-3));
      padding: var(--space-3);
    }

    .parts li {
      flex-wrap: wrap;
    }

    .count {
      flex-basis: 100%;
      padding-left: calc(1.1rem + var(--space-2));
    }
  }
</style>
