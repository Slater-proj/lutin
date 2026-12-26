// The models at a provider's (ADR 0047), their prices and the month's budget (ADR 0050): the shapes of /online/*, how money is told, and which online
// model a conversation uses. Pure functions, tested in online.test.ts; the texts are in messages.ts under `online.*` and `budget.*`.

export interface OnlineProvider {
  id: string;
  name: string;
  site: string;
  key_page: string;
  key: boolean;
  ready: boolean;
  detail: string;
  chosen: string[];
}

/** Dollars per million tokens. */
export interface Price {
  input: number;
  output: number;
  cached?: number | null;
  source: string;
  date: string;
}

export interface OnlineModel {
  id: string;
  name: string;
  context: number;
  output: number;
  capabilities: string[] | null;
  price: Price | null;
  chosen: boolean;
}

export type BudgetLevel = "missing" | "ok" | "alert" | "reached";
export type Spending = { cost?: number; tokens_in?: number; tokens_out?: number; sends?: number };
export interface Budget {
  month: string;
  budget: number | null;
  proposed: number;
  provider_budgets: Record<string, number | null>;
  task_budget: number | null; // the most one task may cost; none: only the month counts
  spent: number;
  waiting: number;
  state: BudgetLevel;
  providers: Record<string, Spending>;
  projects: Record<string, Spending>;
  months: { month: string; spent: number }[];
}
export type OnlineView = { providers: OnlineProvider[]; prices_date: string; budget: Budget };

/** The request that did not leave, as GET /outbound/previews/{id} gives it. */
export interface Preview {
  id: string;
  conversation: string;
  service: string;
  host: string;
  model: string;
  text: string;
  bytes: number;
  masked: number;
  hidden: string[];
  estimate: number | null;
}

/** An online model a conversation uses, or that answers one message; `brief`: the text sent to it instead of the conversation (components/BriefCard.svelte). */
export type OnlineChoice = { engine: string; name: string; model: string; brief?: string };

/** What /conversations/{id}/brief answers: the text to read, or how far the reading of a long document is. `document`: what that reading found. */
export type BriefAnswer = { reading: { done: number; total: number } } | { brief: string; model: string; document?: { read: number; total: number; passages: number } };

/** What a refusal of the outbound gate says, with what was asked: enough to draw the card that lets the person decide. */
export type Refusal = { message: string; rule: string; place: string; host: string; project: string; preview: string; asked: OnlineChoice | null };

/** An online model that may do the last answer better, and why Lutin says so (GET /conversations/{id}/online-advice). */
export type Advice = OnlineChoice & { kind: "code" | "reasoning" | "weak"; reason: string; cost: number };

export const PRESETS = ["off", "economy", "balanced", "quality"] as const;
export type Preset = (typeof PRESETS)[number];

const MARK = "online:";
/** The value of an online model in the model menu: like that of a paired machine, whose id never holds « : ». */
export const onlineValue = (engine: string, model: string): string => `${MARK}${engine}|${model}`;

export function parseOnline(value: string, providers: readonly OnlineProvider[]): OnlineChoice | null {
  if (!value.startsWith(MARK)) return null;
  const cut = value.indexOf("|");
  const provider = providers.find((entry) => entry.id === value.slice(MARK.length, cut));
  return provider ? { engine: provider.id, name: provider.name, model: value.slice(cut + 1) } : null;
}

/** The providers the menus offer: a key, an answer, and models chosen. */
export const offered = (view: OnlineView | null): OnlineProvider[] => (view?.providers ?? []).filter((provider) => provider.ready && provider.chosen.length > 0);

/** An amount in dollars. Under a cent it says so rather than « 0.00 »: a request that costs a little is not free. */
export function dollars(value: number, lang: "en" | "fr"): string {
  const show = (amount: number, digits: number): string => amount.toLocaleString(lang === "fr" ? "fr-FR" : "en-US", { style: "currency", currency: "USD", currencyDisplay: "narrowSymbol", minimumFractionDigits: digits, maximumFractionDigits: digits });
  if (value > 0 && value < 0.01) return "< " + show(0.01, 2);
  return show(value, value >= 1000 && Number.isInteger(value) ? 0 : 2);
}

/** « 1M », « 128k »: the length of a conversation the model reads at once. */
export function shortTokens(count: number): string {
  if (count >= 1_000_000) return `${Math.round(count / 100_000) / 10}M`;
  return count >= 1000 ? `${Math.round(count / 1000)}k` : String(count);
}

const folded = (text: string): string => text.normalize("NFD").replace(/\p{M}/gu, "").toLowerCase();

/** The models whose name holds every word typed; those already chosen first, then the order of the provider. */
export function searched(models: readonly OnlineModel[], query: string, firstOnes: ReadonlySet<string>): OnlineModel[] {
  const words = folded(query).split(/\s+/).filter(Boolean);
  const found = models.filter((model) => words.every((word) => folded(model.name + " " + model.id).includes(word)));
  return [...found.filter((model) => firstOnes.has(model.id)), ...found.filter((model) => !firstOnes.has(model.id))];
}

/** What a person typed as an amount (« 12,50 »), or null when it is not one the server takes. */
export function amount(typed: string | number | null | undefined, zero = false): number | null {
  const text = String(typed ?? "").trim().replace(",", ".");
  if (!/^\d+(\.\d+)?$/.test(text)) return null;
  const value = Number(text);
  return value <= 100_000 && (value > 0 || zero) ? value : null;
}

export const TONES = { missing: "warning", ok: "ok", alert: "warning", reached: "critical" } as const satisfies Record<BudgetLevel, string>;

/** The lines of a group of the budget, the dearest first. */
export function ranked(lines: Record<string, Spending>): (Required<Spending> & { id: string })[] {
  return Object.entries(lines)
    .map(([id, line]) => ({ id, cost: line.cost ?? 0, tokens_in: line.tokens_in ?? 0, tokens_out: line.tokens_out ?? 0, sends: line.sends ?? 0 }))
    .sort((a, b) => b.cost - a.cost || a.id.localeCompare(b.id));
}

export function monthName(month: string, lang: "en" | "fr"): string {
  const [year, number] = month.split("-").map(Number);
  return new Date(year, number - 1, 1).toLocaleDateString(lang === "fr" ? "fr-FR" : "en-GB", { month: "long", year: "numeric" });
}

const KEPT = "lutin-online-model:";
/** The online model of a conversation, kept for this tab: a reload goes on with it, a new tab starts on this machine. */
export function keepChoice(storage: Storage | null, conversation: string, choice: OnlineChoice | null): void {
  try {
    if (choice) storage?.setItem(KEPT + conversation, JSON.stringify(choice));
    else storage?.removeItem(KEPT + conversation);
  } catch {
    // nothing can be kept: the choice lasts as long as the page
  }
}

/** The kept choice, only while the provider still offers that model. */
export function keptChoice(storage: Storage | null, conversation: string, providers: readonly OnlineProvider[]): OnlineChoice | null {
  try {
    const kept = JSON.parse(storage?.getItem(KEPT + conversation) ?? "null") as Partial<OnlineChoice> | null;
    const provider = providers.find((entry) => entry.id === kept?.engine);
    return provider && kept?.model && provider.chosen.includes(kept.model) ? { engine: provider.id, name: provider.name, model: kept.model } : null;
  } catch {
    return null;
  }
}
