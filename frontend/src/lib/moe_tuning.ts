// The search for the best placement of a mixture-of-experts model's experts on llama.cpp (lutin.llamacpp_tuning, 2.1), as the page shows it.
import { t } from "./messages";

export interface Trial {
  cpu_moe_layers: number;
  tokens_per_s: number | null;
  error: string;
}

export interface Tuning {
  state: "idle" | "running" | "done" | "stopped" | string;
  model: string;
  layers: number;
  current: number;
  trials: Trial[];
  best: number | null;
  advice: string;
}

export interface Row {
  layers: number;
  label: string;
  result: string;
  best: boolean;
}

/** One row per setting tried, in the order tried: what it is, its speed or that it did not start, the one proposed marked. */
export function tuningRows(tuning: Tuning): Row[] {
  return tuning.trials.map((trial) => ({
    layers: trial.cpu_moe_layers,
    label:
      (trial.cpu_moe_layers === 0 ? t("moe.auto") : t("moe.layers", trial.cpu_moe_layers, tuning.layers)) +
      (trial.cpu_moe_layers === tuning.current ? " " + t("moe.current") : ""),
    result: trial.tokens_per_s !== null ? t("moe.tokens", trial.tokens_per_s) : t("moe.failed"),
    best: tuning.best === trial.cpu_moe_layers,
  }));
}
