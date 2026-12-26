// What is switched on in the options of a conversation, in the order the button of the composer shows it. Pure functions, tested in
// conversation_options.test.ts.
import type { ConversationOptions } from "./types";

export type OptionSwitch = "web" | "thinking" | "plan_first" | "dry_run" | "auto_approve_writes" | "auto_approve_commands";
const ORDER: OptionSwitch[] = ["web", "thinking", "plan_first", "dry_run", "auto_approve_writes", "auto_approve_commands"];

/** The switches that are on; no web while the machine is in strict offline mode, whatever the conversation says. */
export function switchesOn(options: ConversationOptions, offline: boolean): OptionSwitch[] {
  return ORDER.filter((key) => options[key] && !(key === "web" && offline));
}
