import { api } from "./api";
import type { ConversationOptions, Settings } from "./types";

/** What a new conversation starts with: the settings of the machine, and the two automatic approvals off. */
export async function newConversationOptions(): Promise<ConversationOptions> {
  const settings = await api<Settings>("GET", "/settings");
  return { mode: settings.mode, thinking: settings.thinking, web: settings.web, dry_run: settings.dry_run, plan_first: settings.plan_first, auto_approve_writes: false, auto_approve_commands: false, num_predict: settings.num_predict, mission_hours: 8 };
}
