// Where answers come from (GET /online/place, ADR 0049): the choice of the person for every conversation, and what one conversation or one message does with
// it. Pure functions, tested in answer_place.test.ts; the texts are in messages.ts under `place.*`.
import type { OnlineChoice } from "./online";

export const PLACES = ["local_only", "prefer_local", "prefer_online", "online_only"] as const;
export type AnswerPlace = (typeof PLACES)[number];
export type PlaceReason = "" | "offline" | "no_key" | "no_model" | "budget" | "project";

/** `first`: who answers; `online`: the online model one message may be sent to; `why`: what keeps it from answering. */
export interface PlaceView {
  mode: AnswerPlace;
  first: "here" | "online" | "nowhere";
  online: OnlineChoice | null;
  why: PlaceReason;
}

const KEPT = "lutin-answers-here:";

/** The person took this conversation back to this machine: kept for this tab, or a preference for online models would send it away again. */
export function keepHere(storage: Storage | null, conversation: string, here: boolean): void {
  try {
    if (here) storage?.setItem(KEPT + conversation, "1");
    else storage?.removeItem(KEPT + conversation);
  } catch {
    // nothing can be kept: the choice lasts as long as the page
  }
}

export function keptHere(storage: Storage | null, conversation: string): boolean {
  try {
    return storage?.getItem(KEPT + conversation) === "1";
  } catch {
    return false;
  }
}

/** The online model a conversation starts with, null for this machine: what was chosen in it comes before the choice made for every conversation. */
export const startsWith = (chosen: OnlineChoice | null, here: boolean, place: PlaceView | null): OnlineChoice | null => chosen ?? (!here && place?.first === "online" ? place.online : null);

/** The other place, offered for one message: online when this machine answers, here when an online model does. "" when there is no other place to go. */
export function otherPlace(online: OnlineChoice | null, place: PlaceView | null, localModel: string): "" | "online" | "here" {
  if (!place) return "";
  if (online) return localModel && place.mode !== "online_only" ? "here" : "";
  return place.online && place.mode !== "local_only" ? "online" : "";
}

/** What has to be said by the field: an online model was asked for and does not answer, and why. The card of the gate says the rest. */
export const placeNote = (place: PlaceView | null): PlaceReason => (place && (place.first === "nowhere" || (place.mode === "prefer_online" && place.first === "here")) ? place.why : "");

/** Where each reason is settled. */
export const SETTLED_IN: Record<Exclude<PlaceReason, "">, string> = {
  offline: "#/settings/safety",
  no_key: "#/models/online",
  no_model: "#/models/online",
  budget: "#/journal/budget",
  project: "#/journal/permissions",
};
