// The optional engines for very large models (GET /optional-engines, ADR 0060): Strata, Basalt and Basalt-Ada.

export interface OptionalPack {
  name: string;
  path: string;
  bytes: number;
}

export interface OptionalEngine {
  id: string;
  name: string;
  site: string;
  own_format: boolean; // it reads its own files, not a GGUF
  possible: boolean;
  reason: string; // why not, or what to check first
  folder: string; // where the person put it, "" when it is not known
  packs: OptionalPack[];
  converts: boolean;
  ended: string; // why the server Lutin started stopped by itself, "" otherwise
  started: boolean; // by Lutin
}

export interface OptionalEngines {
  detected: boolean; // false while the graphics cards are not known yet
  engines: OptionalEngine[];
  address: string;
  server: { basalt: boolean; loaded: boolean; percent: number | null } | null; // what answers at the address
  task: { kind: string; engine: string; running: boolean; text: string; error: string; done: number; total: number };
}

export interface ConversionPlan {
  source: string;
  target: string;
  bytes: number;
  free: number;
  fits: boolean;
  exists: boolean;
}

/** The engines this machine can run first, in the order of the server otherwise. */
export const offered = (seen: OptionalEngines): OptionalEngine[] => seen.engines.filter((engine) => engine.possible);

/** Does the server that answers belong to this engine? Only Basalt says what it is; Strata is what answers and is not Basalt. */
export function answers(seen: OptionalEngines, engine: OptionalEngine): boolean {
  if (!seen.server) return false;
  if (engine.started) return true;
  if (seen.engines.some((one) => one.started)) return false;
  return engine.own_format === seen.server.basalt;
}

/** Is it worth asking the server again by itself? While a model loads, a file is converted, or a server Lutin started runs: it may stop by itself. */
export const busy = (seen: OptionalEngines): boolean => seen.task.running || (seen.server !== null && !seen.server.loaded) || seen.engines.some((one) => one.started);

/** The share of a conversion, 0 to 100, or null before anything is written. */
export const share = (task: OptionalEngines["task"]): number | null => (task.total > 0 && task.done > 0 ? Math.min(99, Math.round((100 * task.done) / task.total)) : null);
