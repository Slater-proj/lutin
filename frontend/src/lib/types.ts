// The shapes of /api/v1 (docs/modernization/API_V1.md). The server's contract tests fix them: tests/test_api_v1*.py.
import type { AnswerPlace } from "./answer_place";
import type { AnswerStyle } from "./answer_style";
import type { NewVersion } from "./lutin";
import type { RemoteModels } from "./machines";
import type { Offer } from "./offers";
import type { Place, SentTo } from "./outbound";

export interface Status {
  version: string;
  new_version: NewVersion | null; // a newer Lutin found by the check made at launch, not ignored: the banner
  restart: { needed: boolean; possible: boolean }; // a change waits for the next start; `possible`: something starts Lutin again
  language: string;
  access: { level: string; can_configure: boolean; read_only?: boolean; here?: boolean; docker?: boolean };
  offline: boolean;
  engine: { id: string; name: string; running: boolean; place?: Place | "this_machine" };
  model: string;
  automatic: boolean; // a model is chosen for each question
  installed_models: string[];
  workspace: { path: string };
  can_open_files: boolean; // « Open » asks this machine's system to open a produced file: the browser of this machine only
  active_turns: string[];
  turns: TurnState[];
  pending_approvals: string[];
}

/** Where a running turn is (lutin/turn_state.py). A turn launched by something older than this record is in `active_turns` only. */
export interface TurnState {
  conversation: string;
  state: "running" | "waiting_approval" | "stalled" | "cancelled";
  phase: "context" | "model" | "tool";
  step: number;
  detail: string;
  elapsed_s: number;
  idle_s: number;
  messages_from?: number | null; // where this turn's messages begin among the stored ones (V2 F-6)
  holder?: "conversation" | "task" | "mission"; // what the turn is, and its name: the title of the conversation, the name of the task or mission
  name?: string;
}

export interface ConversationSummary {
  id: string;
  title: string;
  updated_at: string;
  message_count: number;
  pinned: boolean;
  origin_machine: string;
  project?: string; // the id of its project; "" before its first answer
}

/** A stored message keeps the chat format of the engines. */
export interface StoredMessage {
  role: "system" | "user" | "assistant" | "tool";
  content?: string;
  thinking?: string;
  reflexion?: string; // what the model thought before this answer, under the name it is stored with
  tool_name?: string;
  images?: string[]; // identifiers of the images sent with this message
  pieces?: { id: string; nom: string }[]; // the documents sent with it
  medias?: string[]; // a tool result: the images it generated (read as the images sent)
  medias_fichiers?: Record<string, string>; // where each generated image is saved on the disk
  fichiers_joints?: StoredProduced[]; // a tool result: the files it created
  alerte_secret?: string; // the person's message or a tool result held a secret: the line that said so (ADR 0037)
  tool_calls?: { function?: { name?: string; arguments?: unknown } }[];
  epingle?: boolean; // pinned: kept in front of the model
  unfinished?: "stopped" | "cut" | "length"; // an answer without its end: stopped by the person, cut by the engine or the network, or at its longest
  edited?: boolean; // an answer the person corrected
  versions?: { at: number; count: number }; // a request asked again or rewritten: which of its versions is on screen (from 0), and how many there are
  said_by_lutin?: KeptSaying[]; // what Lutin said of a problem of this turn: still there when the conversation is opened again
  sent_to?: SentTo; // this answer did not come from this machine: where its request went (M-9)
  ts?: string; // when it was written (ISO, local time of the server)
}

/** What a turn said of a problem, kept with the last message (src/lutin/lutin_guide.py). */
export interface KeptSaying {
  kind: "error" | "refusal" | "notice";
  text: string;
  advice?: Offer[];
  engine?: { reason?: string; actions?: string[] };
  refusal?: { rule?: string; place?: string; host?: string; project?: string; preview?: string; engine?: string; model?: string };
}

/** A file a tool created, as stored in its result (French names inside the messages, as `pieces`). */
export interface StoredProduced {
  id: string;
  nom: string;
  taille?: number;
  chemin?: string;
}

export interface Conversation {
  id: string;
  title: string;
  created_at: string;
  updated_at: string;
  pinned: boolean;
  temporary?: boolean; // a temporary chat: kept in the server's memory only, gone when closed
  summary: string;
  messages: StoredMessage[];
  /** The figures of its last answer, as the engine gave them; null before the first, or when the engine does not give them. */
  context?: { used: number; total: number } | null;
  speed?: { write_tokens_per_s: number; read_tokens_per_s: number | null; load_s: number | null; total_s: number | null; tokens: number | null; cached_tokens?: number | null } | null;
}

export interface Settings {
  mode: "general" | "technical" | "scenario" | "research" | "chat";
  thinking: boolean;
  web: boolean;
  dry_run: boolean;
  plan_first: boolean;
  num_predict: number;
}

export interface ConversationOptions {
  mode: "general" | "technical" | "scenario" | "research" | "chat" | "mission";
  thinking: boolean;
  web: boolean;
  dry_run: boolean;
  plan_first: boolean;
  auto_approve_writes: boolean;
  auto_approve_commands: boolean;
  num_predict: number;
  mission_hours: number;
  /** Where this conversation is answered: "" as everywhere else (lib/answer_place.ts). Absent: an older server. */
  answer_place?: AnswerPlace | "";
  /** By which online model, "engine|model"; "" for the one Lutin takes. */
  online_model?: string;
  /** How this conversation answers (lib/answer_style.ts): nothing in it for Lutin's own style. */
  style?: AnswerStyle;
}

export interface Download {
  name: string;
  state: "downloading" | "done" | "failed" | "stopped";
  done_bytes: number;
  total_bytes: number;
  text: string;
  restart_engine_advised: boolean;
  update_engine_advised?: boolean;
}

export interface Models {
  engine: string;
  running: boolean;
  current: string;
  /** Lutin picks a model for each request (absent: an older server). */
  automatic?: boolean;
  models: { name: string; size_bytes: number | null }[];
  downloads: Download[];
  /** The models of the paired machines that answer (lib/machines.ts); empty while the multi-machine mode is off. */
  remote: RemoteModels[];
}

export interface Task {
  text: string;
  state: "todo" | "in_progress" | "done";
}

/** One line of the answer stream (rule 6 of API_V1.md). An event the interface does not know is ignored, never an error. */
export type TurnEvent =
  | { type: "start"; conversation_id: string }
  | { type: "queued"; position: number }
  | { type: "text"; text: string }
  | { type: "thinking"; text: string }
  | { type: "status"; text: string }
  | { type: "notice"; text: string; advice?: Offer[] }
  | { type: "tool_call"; name: string; arguments: unknown }
  | { type: "tool_result"; name: string; text: string; media?: string[]; media_files?: Record<string, string>; attached_files?: StoredProduced[] }
  | { type: "approval_request"; id: string; title: string; detail: string; diff: string; reason?: string; auto_approval_suspended?: boolean; can_remember?: boolean }
  | { type: "auto_approval_suspended"; reason: string }
  | { type: "auto_approval_restored" }
  | { type: "tasks"; tasks: Task[] }
  | { type: "plan_proposal"; steps: string[] }
  | { type: "context"; id: string; model: string; window: number }
  | { type: "dry_run"; title: string; detail: string; diff: string }
  | { type: "error"; error: { code: string; message: string; details?: { rule?: string; place?: string; host?: string; project?: string; preview?: string; reason?: string; actions?: string[]; engine?: string; model?: string }; advice?: Offer[] } }
  | ({ type: "sent" } & SentTo)
  | { type: "tokens"; used: number; total: number; measured: boolean }
  | { type: "speed"; write_tokens_per_s: number; read_tokens_per_s: number | null; load_s: number; total_s: number; tokens: number }
  | { type: "end"; conversation: { id: string; title: string } };

/** Is the model in use in memory? `known` false: the engine cannot say. */
export type InMemory = { known: boolean; loaded: boolean; state?: "loaded" | "loading" | "not_loaded" | "unknown"; loading_bytes?: number };

/** What a check of an answer against the web returns (POST /web-search/preview). */
export type SourceCheck = { query: string; removed: string[]; reasons: string[]; results: { title: string; url: string; extract: string; domain: string }[] };

// A work folder and its project (GET /projects). The settings are null until the data update M-4 (ADR 0029).
export type ProjectPreset = { model?: string; engine?: string; mode?: string; num_ctx?: number };
export type Project = {
  id: string;
  name: string;
  path: string;
  usable: boolean;
  problem: string;
  instructions: string | null;
  preset: ProjectPreset | null;
  secret_ids: string[] | null;
  /** Its root holds what a folder of code holds. */
  code?: boolean;
  agents_md: boolean;
  conversations: number;
};
export type Projects = { projects: Project[]; current: string };
