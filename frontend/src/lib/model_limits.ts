// How far a model really follows, and whether thinking helps it, as the server measured it (`/engines/{id}/limits`, lutin.model_limits).
// Pure functions (tested in model_limits.test.ts).

export interface Trial {
  tokens: number;
  found: number; // of the hidden codes
  seconds: number;
}

export interface Score {
  right: number;
  seconds: number;
}

export interface Limits {
  running: boolean;
  busy: boolean; // a measure runs, of this model or of another
  step: "" | "length" | "thinking";
  trials: Trial[];
  error: string;
  sizes: number[];
  codes: number;
  measure: null | {
    date: string;
    trials: Trial[];
    window: number | null;
    ignored: boolean;
    thinking: null | { questions: number; without: Score; with: Score; advised: "" | "on" | "off" };
    advice: string[];
  };
  thinking_default: boolean;
}

export type Mark = "held" | "lost" | "next" | "untried";

export interface Step {
  tokens: number;
  mark: Mark;
}

/** The scale of the lengths: what was held, where it was lost, what was not tried. While it runs, the next one is marked. */
export function scale(limits: Limits): Step[] {
  const trials = limits.running ? limits.trials : (limits.measure?.trials ?? []);
  return limits.sizes.map((size, index) => {
    const trial = trials[index];
    if (trial) return { tokens: size, mark: trial.found === limits.codes ? "held" : "lost" };
    return { tokens: size, mark: limits.running && limits.step === "length" && index === trials.length ? "next" : "untried" };
  });
}

/** 16384 → « 16 k »: the lengths of a scale. */
export const short = (tokens: number): string => `${Math.round(tokens / 1024)}\u202fk`;
