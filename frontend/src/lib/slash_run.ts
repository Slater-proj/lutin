// What each « / » command does in the Chat: the commands that change the screen go through `ctx`, the others call the server and say what happened.
import { api, ApiError } from "./api";
import { t, type MessageKey } from "./messages";
import { joined } from "./kept_fields";
import { isCommandName, PROMPT_NAME, promptRequest } from "./prompts";
import { MODE_NAMES, onOff, plainName, type Parsed } from "./slash";
import type { Conversation, ConversationOptions, Models } from "./types";

/** What a command reads and changes of the Chat screen: its state (accessors) and its actions. */
export interface SlashContext {
  commandNotice: string;
  commandRunning: boolean; // a command waits for the server: a second one that would wait too is refused
  showHelp: boolean;
  draft: string;
  toolsOpen: boolean;
  titleDraft: string;
  renaming: boolean;
  models: Models | null;
  changesTick: number;
  readonly conversation: Conversation | null;
  readonly where: string; // the machine that holds the open conversation: "" for this one
  readonly busy: boolean;
  readonly meterContext: { used: number; total: number } | null;
  readonly meterSpeed: number | null;
  guarded(action: () => Promise<void>): Promise<void>;
  send(text?: string): Promise<void>; // what the field holds, or `text`, which leaves the field alone
  startNew(): void;
  stop(): Promise<void>;
  regenerate(): void;
  startRename(): void;
  saveRename(): Promise<void>;
  togglePin(): Promise<void>;
  remove(entry: { id: string; title: string }, machine?: string): void | Promise<void>;
  reloadConversation(): Promise<void>;
  changeOptions(patch: Partial<ConversationOptions>): Promise<boolean>; // false: refused, `problem` says why
  onchanged(): void;
  refreshCommands(): Promise<void>; // the commands of the project and the saved prompts, read again
}

export async function runSlashCommand(parsed: Parsed, ctx: SlashContext): Promise<void> {
  ctx.commandNotice = "";
  ctx.showHelp = false;
  const id = ctx.conversation?.id ?? "";
  const typed = ctx.draft;
  const shown = (): boolean => (ctx.conversation?.id ?? "") === id;
  const done = (text = ""): void => {
    if (ctx.draft === typed) ctx.draft = ""; // what was typed while the command worked stays
    if (shown()) ctx.commandNotice = text; // not over another conversation opened meanwhile
  };
  /** A command the server answers after a moment: the field is free at once, a line says that it works, and it comes back when it was refused. */
  const waitFor = async (name: string, action: () => Promise<void>): Promise<void> => {
    if (ctx.commandRunning) return void (ctx.commandNotice = t("slash.still_working"));
    const working = t("slash.working", name);
    let answered = false;
    ctx.commandRunning = true;
    ctx.draft = "";
    ctx.commandNotice = working;
    await ctx.guarded(async () => {
      await action();
      answered = true;
    });
    ctx.commandRunning = false;
    if (ctx.commandNotice === working) ctx.commandNotice = "";
    if (!answered && shown() && !ctx.draft.trim()) ctx.draft = typed;
  };
  if (parsed.kind === "unknown") {
    ctx.commandNotice = t("slash.unknown", parsed.name);
    return;
  }
  if (parsed.kind === "project") {
    let text = "";
    await waitFor(parsed.name, async () => {
      text = (await api<{ text: string }>("GET", `/project-commands/${encodeURIComponent(parsed.name)}?args=${encodeURIComponent(parsed.arg)}`)).text;
    });
    if (!text || !shown()) return;
    if (ctx.draft.trim() && !ctx.busy) return ctx.send(text); // what was typed meanwhile stays in the field
    ctx.draft = joined(text, ctx.draft);
    if (!ctx.busy) await ctx.send();
    return;
  }
  const arg = parsed.arg;
  const flag = onOff(arg);
  const option = { think: "thinking", web: "web", files: "auto_approve_writes", commands: "auto_approve_commands", dryrun: "dry_run" } as const;
  const here = id && !ctx.where; // a conversation of this machine is open
  switch (parsed.command) {
    case "help":
      ctx.draft = "";
      ctx.showHelp = true;
      return;
    case "new":
      done();
      ctx.startNew();
      return;
    case "stop":
      done();
      await ctx.stop();
      return;
    case "retry":
      done();
      ctx.regenerate();
      return;
    case "git":
      done();
      location.hash = "#/projects";
      return;
    case "health":
      done();
      location.hash = "#/machines/health";
      return;
    case "compact":
      if (!id || ctx.where) return done(t("slash.no_conversation"));
      await waitFor(parsed.command, async () => {
        const answer = await api<{ before: number; after: number }>("POST", `/conversations/${encodeURIComponent(id)}/compact`, {});
        done(t("slash.compacted", answer.before, answer.after));
        await ctx.reloadConversation();
      });
      return;
    case "model":
      if (!arg) return done(t("slash.model_now", ctx.models?.current ?? ""));
      await waitFor(parsed.command, async () => {
        await api("PATCH", "/settings", { model: arg, machine: "" }); // a model of this machine, as the selector sends it
        ctx.models = await api<Models>("GET", "/models");
        done(t("slash.model_set", arg));
        ctx.onchanged();
      });
      return;
    case "mode": {
      const mode = MODE_NAMES[plainName(arg)];
      if (!mode) return done(t("slash.expected", t("slash.a.mode").replaceAll("|", ", ")));
      if (ctx.where) return done(t("slash.no_conversation")); // its options are kept by the machine that holds it
      if (!(await ctx.changeOptions({ mode: mode as ConversationOptions["mode"] }))) return;
      return done(t("slash.set", t(("opt.mode." + mode) as MessageKey)));
    }
    case "rename":
      if (!ctx.conversation) return done(t("slash.no_conversation"));
      if (!arg) return done(), ctx.startRename();
      ctx.titleDraft = arg;
      ctx.renaming = true;
      done();
      await ctx.saveRename();
      return;
    case "pin":
      if (!ctx.conversation) return done(t("slash.no_conversation"));
      done();
      await ctx.togglePin();
      return;
    case "delete":
      if (!ctx.conversation) return done(t("slash.no_conversation"));
      done();
      await ctx.remove(ctx.conversation, ctx.where);
      return;
    case "undo":
      if (!here) return done(t("slash.no_conversation"));
      await waitFor(parsed.command, async () => {
        const changes = await api<{ files: unknown[] }>("GET", `/conversations/${encodeURIComponent(id)}/changes`);
        if (!changes.files?.length) return done(t("slash.no_changes"));
        if (!confirm(t("slash.undo_confirm"))) return done();
        const undone = await api<{ restored: string[] }>("POST", `/conversations/${encodeURIComponent(id)}/changes/undo`, {});
        done(t("slash.undone", undone.restored.join(", ")));
        ctx.changesTick += 1;
        await ctx.reloadConversation();
      });
      return;
    case "changes":
      if (!here) return done(t("slash.no_conversation"));
      done(t("slash.review_here"));
      document.querySelector(".changes")?.scrollIntoView({ block: "center" });
      return;
    case "export":
    case "handover":
      if (!here) return done(t("slash.no_conversation"));
      ctx.toolsOpen = true;
      return done(t("slash.tools_opened"));
    case "recall":
      if (!arg) return done(t("slash.expected", t("slash.d.recall")));
      await waitFor(parsed.command, async () => {
        const found = await api<{ passages: { title: string; extract: string }[] }>("GET", "/documents/search?q=" + encodeURIComponent(arg));
        done(found.passages.length ? found.passages.slice(0, 5).map((passage) => "• " + passage.title + " — " + passage.extract).join("\n") : t("slash.recall_none", arg));
      });
      return;
    case "learn":
      if (!arg) return done(t("slash.expected", t("slash.d.learn")));
      await waitFor(parsed.command, async () => {
        // a long or several-line argument is the text itself; a short one is a file of the project
        const source = arg.includes("\n") || arg.length > 300 ? { text: arg } : { path: arg };
        try {
          const found = await api<{ target: { skill: string } }>("POST", "/learn", source);
          done(t("slash.learn_done", found.target.skill));
        } catch (cause) {
          if (cause instanceof ApiError && cause.code === "missing_commands") {
            const commands = (cause.details.commands as { command: string }[] | undefined) ?? [];
            return done(t("slash.learn_missing", commands.map((item) => item.command).join(", ")));
          }
          throw cause;
        }
      });
      return;
    case "prompt": {
      const request = promptRequest(arg);
      if (request.kind === "invalid") return done(t("slash.expected", t("slash.d.prompt")));
      if (request.kind === "list") {
        await waitFor(parsed.command, async () => {
          const found = await api<{ prompts: { name: string; description: string }[] }>("GET", "/prompts");
          done(found.prompts.length ? found.prompts.map((prompt) => "/" + prompt.name + " — " + prompt.description).join("\n") : t("prompt.none"));
        });
        return;
      }
      if (!PROMPT_NAME.test(request.name)) return done(t("prompt.bad_name"));
      if (request.kind === "save" && isCommandName(request.name)) return done(t("prompt.reserved", request.name));
      await waitFor(parsed.command, async () => {
        if (request.kind === "save") {
          await api("PUT", `/prompts/${encodeURIComponent(request.name)}`, { text: request.text });
          done(t("prompt.saved", request.name));
        } else {
          await api("DELETE", `/prompts/${encodeURIComponent(request.name)}`);
          done(t("prompt.deleted", request.name));
        }
        await ctx.refreshCommands();
      });
      return;
    }
    case "plan":
      await waitFor(parsed.command, async () => {
        await api("POST", "/projects/map/refresh", {});
        done(t("slash.plan_started"));
      });
      return;
    case "context":
      return done(ctx.meterContext ? t("chat.tokens", ctx.meterContext.used, ctx.meterContext.total) + (ctx.meterSpeed ? " · " + t("chat.speed", ctx.meterSpeed) : "") : t("slash.context_unknown"));
    case "test":
      await waitFor(parsed.command, async () => {
        const checked = await api<{ ok: boolean; checks: { name: string; ok: boolean }[] }>("POST", "/health/self-test", {});
        const failed = checked.checks.filter((check) => !check.ok).map((check) => check.name);
        done(failed.length ? t("slash.test_failed", failed.join(", ")) : t("slash.test_ok", checked.checks.length));
      });
      return;
    case "vram":
      await waitFor(parsed.command, async () => done((await api<{ message: string }>("POST", "/health/free-graphics-memory", {})).message));
      return;
    case "speed":
      done(t("slash.speed_here"));
      location.hash = "#/models/measures";
      return;
    case "access":
      done();
      location.hash = "#/machines/devices";
      return;
    case "memory":
      done();
      location.hash = "#/memory";
      return;
    case "settings":
      done();
      location.hash = "#/settings";
      return;
    case "models":
      done();
      location.hash = "#/models";
      return;
    default:
      if (flag === null) return done(t("slash.expected", t("slash.a.switch").replaceAll("|", ", ")));
      if (ctx.where) return done(t("slash.no_conversation"));
      if (!(await ctx.changeOptions({ [option[parsed.command]]: flag }))) return;
      return done(t("slash.set", parsed.command + " " + (flag ? "on" : "off")));
  }
}
