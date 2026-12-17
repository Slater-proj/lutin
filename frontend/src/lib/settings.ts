// The settings of Lutin on the Settings screen: which ones, in which groups, and how a typed value becomes what the server takes.
// The names are the ones of /api/v1/settings. Pure functions (tested in settings.test.ts); the texts are in messages.ts under `settings.*`.

export type GroupId = "answers" | "safety" | "knowledge" | "machine" | "tools" | "sampling";
export const GROUPS: readonly GroupId[] = ["answers", "safety", "knowledge", "machine", "tools", "sampling"];

export type Field = {
  name: string;
  group: GroupId;
  kind: "boolean" | "number" | "integer" | "select" | "strings" | "text";
  options?: readonly string[];
  min?: number;
  max?: number;
  step?: number;
  /** An empty box means « chosen by Lutin » (the server takes null). */
  nullable?: boolean;
  /** Something that changes what Lutin may do without asking: shown with a warning. */
  risky?: boolean;
};

export const FIELDS: readonly Field[] = [
  { name: "mode", group: "answers", kind: "select", options: ["general", "technical", "scenario", "research", "chat"] },
  { name: "thinking", group: "answers", kind: "boolean" },
  { name: "thinking_steps", group: "answers", kind: "select", options: ["always", "first"] },
  { name: "max_steps", group: "answers", kind: "integer", min: 4, max: 40 },
  { name: "num_ctx", group: "answers", kind: "integer", min: 4096, max: 131072, step: 1024 },
  { name: "num_predict", group: "answers", kind: "integer", min: 0, max: 32768, step: 256 },
  { name: "temperature", group: "answers", kind: "number", min: 0, max: 2, step: 0.1 },
  { name: "advanced", group: "answers", kind: "boolean" },
  { name: "plan_first", group: "answers", kind: "boolean" },
  { name: "loop_guard", group: "answers", kind: "select", options: ["strict", "normal", "lenient"] },
  { name: "auxiliary_model", group: "answers", kind: "text" },

  { name: "auto_approve_writes", group: "safety", kind: "boolean", risky: true },
  { name: "auto_approve_commands", group: "safety", kind: "boolean", risky: true },
  { name: "dry_run", group: "safety", kind: "boolean" },
  { name: "undo_turns", group: "safety", kind: "integer", min: 1, max: 50 },
  { name: "undo_file_max_mb", group: "safety", kind: "integer", min: 1, max: 2000 },
  { name: "trash_max_gb", group: "safety", kind: "number", min: 0.01, max: 100, step: 0.01 },
  { name: "trash_max_days", group: "safety", kind: "integer", min: 1, max: 3650 },
  { name: "snapshot_max_gb", group: "safety", kind: "number", min: 0.01, max: 50, step: 0.01 },
  { name: "snapshots_per_folder", group: "safety", kind: "integer", min: 1, max: 200 },
  { name: "snapshots_total_gb", group: "safety", kind: "number", min: 0.05, max: 500, step: 0.05 },
  { name: "commands_without_approval", group: "safety", kind: "strings", risky: true },
  { name: "disabled_tools", group: "safety", kind: "strings" },

  { name: "web", group: "knowledge", kind: "boolean" },
  { name: "auto_recall", group: "knowledge", kind: "select", options: ["scenario", "always", "never"] },
  { name: "semantic_search", group: "knowledge", kind: "boolean" },
  { name: "project_file_index", group: "knowledge", kind: "boolean" },
  { name: "embedding_model", group: "knowledge", kind: "text" },
  { name: "progress_sheet_share", group: "knowledge", kind: "integer", min: 5, max: 25 },
  { name: "progress_sheet_scribe", group: "knowledge", kind: "boolean" },
  { name: "conversation_backup", group: "knowledge", kind: "boolean" },

  { name: "memory_budget_gb", group: "machine", kind: "number", min: 0, max: 4096, step: 0.5 },
  { name: "resource_guard", group: "machine", kind: "boolean" },
  { name: "ram_threshold_gb", group: "machine", kind: "number", min: 0.5, max: 64, step: 0.5 },
  { name: "disk_threshold_gb", group: "machine", kind: "number", min: 1, max: 2000, step: 1 },
  { name: "data_cap_gb", group: "machine", kind: "number", min: 0.2, max: 500, step: 0.1 },
  { name: "command_ram_limit_gb", group: "machine", kind: "number", min: 0, max: 256, step: 0.5 },
  { name: "command_process_limit", group: "machine", kind: "integer", min: 0, max: 100000 },
  { name: "free_for_comfyui", group: "machine", kind: "boolean" },
  { name: "machine_advice", group: "machine", kind: "boolean" },
  { name: "routing", group: "machine", kind: "boolean" },
  { name: "fallback_chain", group: "machine", kind: "strings", risky: true },
  { name: "num_thread", group: "machine", kind: "integer", min: 1, max: 256, nullable: true },
  { name: "keep_alive_min", group: "machine", kind: "integer", min: 0, max: 240, nullable: true },

  { name: "tool_command_timeout_s", group: "tools", kind: "integer", min: 10, max: 3600 },
  { name: "tool_search_timeout_s", group: "tools", kind: "integer", min: 5, max: 180 },
  { name: "tool_output_max", group: "tools", kind: "integer", min: 2000, max: 60000 },
  { name: "tool_read_max", group: "tools", kind: "integer", min: 2000, max: 60000 },
  { name: "extra_ignored_folders", group: "tools", kind: "strings" },
  { name: "tool_grammar", group: "tools", kind: "boolean" },
  { name: "curator", group: "tools", kind: "boolean" },
  { name: "curator_days", group: "tools", kind: "integer", min: 7, max: 3650 },

  { name: "top_p", group: "sampling", kind: "number", min: 0, max: 1, step: 0.05, nullable: true },
  { name: "top_k", group: "sampling", kind: "number", min: 0, max: 200, step: 1, nullable: true },
  { name: "min_p", group: "sampling", kind: "number", min: 0, max: 1, step: 0.01, nullable: true },
  { name: "repeat_penalty", group: "sampling", kind: "number", min: 0.8, max: 2, step: 0.05, nullable: true },
];

export type Value = boolean | number | string | string[] | null;

/** What may run without an approval, what widens power (automatic approvals, workspace network, engine fallback, machines) and what destroys
 *  data when lowered (trash, snapshots, undo, traces) are changed only by whoever can configure Lutin, on a route of their own. The list is
 *  the one of api_v1.TOOL_SAFETY: a test of the server compares the two. */
export const TOOL_SAFETY: ReadonlySet<string> = new Set([
  "commands_without_approval",
  "disabled_tools",
  "tool_command_timeout_s",
  "auto_migrate",
  "team_mode",
  "otlp_export",
  "otlp_endpoint",
  "otlp_allow_remote",
  "otlp_content",
  "auto_approve_writes",
  "auto_approve_commands",
  "docker_network",
  "docker_image",
  "traces",
  "trace_retention_days",
  "trash_max_gb",
  "trash_max_days",
  "snapshot_max_gb",
  "snapshots_per_folder",
  "snapshots_total_gb",
  "undo_turns",
  "undo_file_max_mb",
  "learning_auto",
  "curator",
  "curator_days",
  "locked_skills",
  "cluster",
  "fallback_chain",
  "command_ram_limit_gb",
  "command_process_limit",
  "resource_guard",
  "loop_guard",
  "conversation_backup",
  "ram_threshold_gb",
  "disk_threshold_gb",
  "data_cap_gb",
]);

export function settingsPath(name: string): "/settings" | "/settings/tool-safety" {
  return TOOL_SAFETY.has(name) ? "/settings/tool-safety" : "/settings";
}

export function fieldsOf(group: GroupId): Field[] {
  return FIELDS.filter((field) => field.group === group);
}

// The sections of the Settings screen, one shown at a time (docs/modernization/INTERFACE.md, « Layout and widths »). A part is a group of fields or
// a component of its own; the screen draws them in this order: what a person changes first at the top, what only an expert touches (the
// lending of the machine, the limits of the tools, the model that searches by meaning) after.
export type Part = GroupId | "language" | "display" | "notifications" | "approval_rules" | "devices" | "lending" | "health" | "backup" | "lutin_version" | "offline" | "access" | "github" | "tuning" | "documents" | "storage" | "helpers" | "web_search" | "memory" | "skills" | "saved_prompts" | "third_party_skills" | "followed_jobs" | "workspaces" | "metrics" | "replay" | "security_overview" | "trajectory_exports" | "auxiliary_models" | "api_centre";
export const SECTIONS = {
  general: ["language", "display", "answers", "lutin_version", "notifications", "github", "auxiliary_models"],
  safety: ["security_overview", "offline", "safety", "approval_rules"],
  devices: ["access", "devices"],
  api: ["api_centre"],
  machine: ["machine", "tuning", "lending"],
  health: ["health"],
  diagnostics: ["followed_jobs", "workspaces", "metrics", "replay"],
  data: ["backup", "storage"],
  knowledge: ["knowledge", "web_search", "memory", "documents", "trajectory_exports"],
  tools: ["skills", "saved_prompts", "third_party_skills", "tools", "helpers"],
  advanced: ["sampling"],
} as const satisfies Record<string, readonly Part[]>;
export type SectionId = keyof typeof SECTIONS;
export const SECTION_IDS = Object.keys(SECTIONS) as SectionId[];

/** The section named in the address (`#/settings/safety`), or null when none is named or the name is unknown (the screen then opens the first
 *  one, or the list of sections on a phone). */
export function sectionOf(hash: string): SectionId | null {
  const name = hash.replace(/^#\/?/, "").split("/")[1] ?? "";
  return (SECTION_IDS as string[]).includes(name) ? (name as SectionId) : null;
}

/** What the server takes for what was typed, or an error key when it cannot be a value of this field. Empty = null for a field that allows it. */
export function parseTyped(field: Field, raw: string): { ok: true; value: Value } | { ok: false; error: "number" | "range" } {
  if (field.kind === "strings") {
    return { ok: true, value: raw.split(/\r?\n/).map((line) => line.trim()).filter(Boolean) };
  }
  if (field.kind === "text") {
    return { ok: true, value: raw.trim() };
  }
  if (field.kind !== "number" && field.kind !== "integer") {
    return { ok: true, value: raw };
  }
  if (raw.trim() === "") {
    return field.nullable ? { ok: true, value: null } : { ok: false, error: "number" };
  }
  const value = Number(raw.replace(",", "."));
  if (!Number.isFinite(value) || (field.kind === "integer" && !Number.isInteger(value))) return { ok: false, error: "number" };
  if ((field.min !== undefined && value < field.min) || (field.max !== undefined && value > field.max)) return { ok: false, error: "range" };
  return { ok: true, value };
}

/** What a box shows for a stored value. */
export function shown(field: Field, value: Value | undefined): string {
  if (value === null || value === undefined) return "";
  if (Array.isArray(value)) return value.join("\n");
  return String(value);
}
