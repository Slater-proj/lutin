// The commands typed in the Chat (« /compact », « /web off »…) and those of a Claude project (docs/modernization/PARITY.md, item 15). Pure functions,
// tested in slash.test.ts: what is typed becomes a known command with its argument, or a command of the project, or nothing. The French names of the
// old page are kept as aliases, so a habit does not break.

export type CommandName =
  | "help" | "new" | "compact" | "stop" | "retry" | "git" | "health" | "model" | "mode" | "think" | "web" | "files" | "commands"
  | "dryrun" | "rename" | "pin" | "delete" | "undo" | "changes" | "export" | "handover" | "recall" | "plan" | "context" | "test" | "vram" | "speed"
  | "access" | "memory" | "settings" | "models" | "learn" | "prompt";

/** What follows the name of a command, said in the language of the page by the text « slash.a.<arg> ». */
export type Argument = "name" | "mode" | "switch" | "title" | "words" | "file" | "prompt";
/** `fr`: the name the French page shows; it is one of the aliases once its accents are off. */
export type Command = { name: CommandName; fr?: string; aliases: readonly string[]; arg?: Argument; soft?: boolean };

export const COMMANDS: readonly Command[] = [
  { name: "help", fr: "aide", aliases: ["aide", "?"] },
  { name: "new", fr: "nouveau", aliases: ["clear", "nouveau"] },
  { name: "compact", aliases: [] },
  { name: "stop", aliases: [] },
  { name: "retry", fr: "régénérer", aliases: ["regenerer"] },
  { name: "git", aliases: [] },
  { name: "health", fr: "santé", aliases: ["sante"] },
  { name: "model", fr: "modèle", aliases: ["modele"], arg: "name" },
  { name: "mode", aliases: [], arg: "mode" },
  { name: "think", fr: "réflexion", aliases: ["reflexion"], arg: "switch" },
  { name: "web", aliases: [], arg: "switch" },
  { name: "files", fr: "fichiers", aliases: ["fichiers", "accord"], arg: "switch" },
  { name: "commands", fr: "commandes", aliases: ["commandes"], arg: "switch" },
  // The other commands of the old page (parity, 2026-11-22), most of them a shortcut to what a button already does. `soft`: a command of the Claude
  // project with the same name (« /test », « /plan » are common there) wins over it. « /memoire » is not one of them: ADR 0019 took it away.
  { name: "dryrun", fr: "essai", aliases: ["essai"], arg: "switch", soft: true },
  { name: "rename", fr: "renommer", aliases: ["renommer"], arg: "title", soft: true },
  { name: "pin", fr: "épingler", aliases: ["epingler"], soft: true },
  { name: "delete", fr: "supprimer", aliases: ["supprimer"], soft: true },
  { name: "undo", fr: "annuler", aliases: ["annuler"], soft: true },
  { name: "changes", fr: "revue", aliases: ["revue"], soft: true },
  { name: "export", aliases: [], soft: true },
  { name: "handover", fr: "reprise", aliases: ["resume", "reprise"], soft: true },
  { name: "recall", fr: "rappeler", aliases: ["rappeler"], arg: "words", soft: true },
  { name: "plan", aliases: [], soft: true },
  { name: "context", fr: "contexte", aliases: ["contexte"], soft: true },
  { name: "test", aliases: [], soft: true },
  { name: "vram", aliases: [], soft: true },
  { name: "speed", fr: "vitesse", aliases: ["vitesse", "pc"], soft: true },
  { name: "access", fr: "accès", aliases: ["acces"], soft: true },
  { name: "memory", aliases: [], soft: true },
  { name: "settings", fr: "réglages", aliases: ["reglages"], soft: true },
  { name: "models", fr: "modèles", aliases: ["modeles"], soft: true },
  { name: "learn", fr: "apprendre", aliases: ["apprendre"], arg: "file", soft: true },
  { name: "prompt", aliases: ["prompts"], arg: "prompt" },
];

/** The French mode names of the old page, and the v1 ones. */
export const MODE_NAMES: Record<string, string> = {
  general: "general", polyvalent: "general", technical: "technical", technique: "technical", code: "technical", scenario: "scenario", ecriture: "scenario", research: "research", recherche: "research",
  chat: "chat", discussion: "chat",
};

/** A name as it is compared: « /Réglages » is « /reglages ». */
export function plainName(name: string): string {
  return name.normalize("NFD").replace(/\p{M}/gu, "").toLowerCase();
}

/** The name of a command on a page in that language. */
export function shownName(command: Command, lang: "en" | "fr"): string {
  return (lang === "fr" && command.fr) || command.name;
}

/** true for on/oui/yes/1, false for off/non/no/0, null otherwise. */
export function onOff(arg: string): boolean | null {
  const value = arg.trim().toLowerCase();
  if (["on", "oui", "yes", "1"].includes(value)) return true;
  if (["off", "non", "no", "0"].includes(value)) return false;
  return null;
}

export type Parsed = { kind: "command"; command: CommandName; arg: string } | { kind: "project"; name: string; arg: string } | { kind: "unknown"; name: string };

/** What a message that starts with « / » asks for; null for an ordinary message (or « // », which sends a slash on purpose). */
export function parse(text: string, projectCommands: readonly string[] = []): Parsed | null {
  const typed = text.trim();
  if (!typed.startsWith("/") || typed.startsWith("//") || typed.length === 1) return null;
  const space = typed.search(/\s/);
  const written = (space < 0 ? typed.slice(1) : typed.slice(1, space)).toLowerCase();
  const name = plainName(written);
  const arg = space < 0 ? "" : typed.slice(space + 1).trim();
  const known = COMMANDS.find((command) => command.name === name || command.aliases.includes(name));
  const project = projectCommands.find((command) => command.toLowerCase() === written || command.toLowerCase() === name);
  if (known && !(known.soft && project)) return { kind: "command", command: known.name, arg };
  if (project) return { kind: "project", name: project, arg };
  return { kind: "unknown", name: written };
}

/** A line of the list: `name` is what is typed after « / », in the language of the page; `command` is null for a command of the project or a saved prompt. */
export type Suggestion = { name: string; command: CommandName | null; arg?: Argument };

/** The commands that begin with what is typed after « / » (before any space), known ones first, then the project's. */
export function suggest(text: string, projectCommands: readonly string[] = [], lang: "en" | "fr" = "en"): Suggestion[] {
  const typed = text.trimStart();
  if (!typed.startsWith("/") || /\s/.test(typed)) return [];
  const start = plainName(typed.slice(1));
  const known = COMMANDS.filter((command) => !(command.soft && projectCommands.some((name) => plainName(name) === command.name)))
    .filter((command) => command.name.startsWith(start) || command.aliases.some((alias) => alias.startsWith(start)))
    .map((command) => ({ name: shownName(command, lang), command: command.name, arg: command.arg }));
  const project = projectCommands.filter((name) => plainName(name).startsWith(start)).map((name) => ({ name, command: null }));
  return [...known, ...project];
}
