// Where answers come from (GET /online/place, ADR 0049): the choice of the person for every conversation, and what one conversation or one message does with
// it. Pure functions, tested in answer_place.test.ts; the texts are in messages.ts under `place.*`.
import type { OnlineChoice } from "./online";
import type { ConversationOptions } from "./types";

export const PLACES = ["local_only", "prefer_local", "prefer_online", "online_only"] as const;
export type AnswerPlace = (typeof PLACES)[number];
export type PlaceReason = "" | "offline" | "no_key" | "no_model" | "budget" | "project";

/** `first`: who answers; `online`: the online model one message may be sent to; `why`: what keeps it from answering. */
export interface PlaceView {
  mode: AnswerPlace;
  first: "here" | "online" | "nowhere";
  online: OnlineChoice | null;
  why: PlaceReason;
  /** The choice made for every conversation, and whether this one says otherwise. */
  everywhere: AnswerPlace;
  own: boolean;
}

/** What the options of a conversation become when the person picks a model of this machine (`null`) or an online one in it: picking is choosing the place too,
 *  so that what is read under the field is what happens. « Only this machine » is never left that way. */
export function picked(choice: OnlineChoice | null, place: PlaceView | null): Partial<ConversationOptions> {
  if (choice === null) return place?.mode === "prefer_online" || place?.mode === "online_only" ? { answer_place: ownPlace("prefer_local", place) } : {};
  const model = `${choice.engine}|${choice.model}`;
  return place?.mode === "online_only" ? { online_model: model } : { answer_place: ownPlace("prefer_online", place), online_model: model };
}

/** The option of a conversation that gives this place: nothing when it is already the one chosen for all of them. */
export const ownPlace = (wanted: AnswerPlace, place: PlaceView | null): AnswerPlace | "" => (wanted === place?.everywhere ? "" : wanted);

/** The question asked about the next conversation, which is not made yet: what was chosen for it goes along. */
export function nextPlace(chosen: Partial<ConversationOptions>): string {
  const asked = new URLSearchParams();
  if (chosen.answer_place) asked.set("place", chosen.answer_place);
  if (chosen.online_model) asked.set("model", chosen.online_model);
  const query = asked.toString();
  return "/online/place" + (query && "?" + query);
}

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
