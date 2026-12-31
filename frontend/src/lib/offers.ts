// A setting Lutin or its model proposes to change (src/lutin/lutin_guide.py): what it is now, what it would be, and why. Pure functions, tested in offers.test.ts.
import { known, language, t } from "./messages";

export interface Offer {
  setting: string;
  value: unknown;
  before: unknown;
  /** `conversation`: an option of this conversation alone; `model`: the size of the context of the model in use alone. */
  scope: "everywhere" | "conversation" | "model";
  name: string;
  why: string;
  /** What the page does once it is written: the answer goes on, the same request is asked again, or nothing. */
  then: "continue" | "again" | "";
}

const NO_LIMIT = new Set(["num_predict"]); // 0 means « as long as it wants »

/** A value as a person reads it. */
export function valueText(setting: string, value: unknown): string {
  if (value === null || value === undefined || value === "") return t("offer.automatic");
  if (typeof value === "boolean") return t(value ? "offer.yes" : "offer.no");
  if (typeof value === "number") {
    if (value === 0 && NO_LIMIT.has(setting)) return t("offer.no_limit");
    return value.toLocaleString(language(), { maximumFractionDigits: 3 }); // the name of the setting says its unit
  }
  return known(`settings.o.${setting}.${String(value)}`) ?? String(value);
}

/** Where an offer is written, and what is written there. */
export const written = (offer: Offer): Record<string, unknown> => ({
  [offer.setting]: offer.value,
  ...(offer.scope === "model" ? { num_ctx_auto: true } : {}),
});
