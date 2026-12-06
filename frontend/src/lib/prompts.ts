// The prompt library in the Chat: « /prompt save recap Summarise this: $ARGUMENTS », « /prompt delete recap », « /prompt » (the list). A saved prompt is then called
// with its name, « /recap the budget », like a command of a Claude project. Pure functions, tested in prompts.test.ts; the server checks the name and the text again.
import { COMMANDS } from "./slash";

/** The names the server accepts: lower-case letters, digits, « - » and « _ », 40 at most, starting with a letter or a digit. */
export const PROMPT_NAME = /^[a-z0-9][a-z0-9_-]{0,39}$/;

export type PromptRequest = { kind: "list" } | { kind: "save"; name: string; text: string } | { kind: "delete"; name: string } | { kind: "invalid" };

/** What the argument of « /prompt » asks for: nothing (or « list ») lists, « save <name> <text> » saves, « delete <name> » deletes; the old French words work too. */
export function promptRequest(arg: string): PromptRequest {
  const typed = arg.trim();
  if (!typed || /^(list|liste)$/i.test(typed)) return { kind: "list" };
  const save = /^(?:save|enregistrer|sauver)\s+(\S+)\s+([\s\S]+)$/i.exec(typed);
  if (save) return { kind: "save", name: save[1].toLowerCase(), text: save[2].trim() };
  const remove = /^(?:delete|supprimer)\s+(\S+)$/i.exec(typed);
  if (remove) return { kind: "delete", name: remove[1].toLowerCase() };
  return { kind: "invalid" };
}

/** A name that is a command of Lutin itself (or an alias of one): a prompt with it could never be called, the command would win. */
export function isCommandName(name: string): boolean {
  return name === "prompt" || COMMANDS.some((command) => command.name === name || command.aliases.includes(name));
}
