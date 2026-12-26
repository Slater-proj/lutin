// What Lutin can do, in the words a person would type in the Ctrl+K palette: a feature is found without knowing on which screen it is, nor what Lutin
// calls it. Each one has a message `can.<id>` (what it does) and `can.<id>.words` (the other words for it, searched and never shown).
import type { IconName } from "../components/Icon.svelte";
import type { PaletteEntry } from "./palette";

/** `target`: an address, or `ask:<what>` for the chat (lib/chat_ask). */
export const ABILITIES = [
  { id: "temporary", icon: "private", target: "ask:temporary" },
  { id: "style", icon: "style", target: "ask:style" },
  { id: "research", icon: "research", target: "ask:research" },
  { id: "voice", icon: "mic", target: "#/settings/general" },
  { id: "image", icon: "spark", target: "#/extensions/addons" },
  { id: "files", icon: "models", target: "#/models/installed" },
  { id: "api", icon: "machines", target: "#/machines/api" },
  { id: "phone", icon: "machines", target: "#/machines/devices" },
  { id: "lend", icon: "machines", target: "#/machines/lending" },
  { id: "prompts", icon: "write", target: "#/extensions/prompts" },
  { id: "meaning", icon: "memory", target: "#/memory/documents" },
  { id: "speed", icon: "models", target: "#/models/measures" },
  { id: "engine", icon: "models", target: "#/models/engines" },
  { id: "online", icon: "cloud", target: "#/models/online" },
  { id: "left", icon: "journal", target: "#/journal/sends" },
  { id: "backup", icon: "settings", target: "#/settings/data" },
  { id: "remember", icon: "memory", target: "#/memory/context" },
] as const satisfies readonly { id: string; icon: IconName; target: string }[];

export function abilityEntries(label: (key: string) => string, group: string): PaletteEntry[] {
  return ABILITIES.map(({ id, icon, target }): PaletteEntry => ({ kind: "action", label: label("can." + id), group, target, icon, hidden: label("can." + id + ".words") }));
}
