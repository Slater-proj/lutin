import { describe, expect, it } from "vitest";
import { nextPlace, otherPlace, picked, placeNote, type PlaceView } from "./answer_place";

const model = { engine: "anthropic", name: "Claude", model: "big" };
const other = { engine: "mistral", name: "Mistral", model: "small" };
const view = (extra: Partial<PlaceView> = {}): PlaceView => ({ mode: "prefer_local", first: "here", online: model, why: "", everywhere: "prefer_local", own: false, ...extra });
const online = view({ mode: "prefer_online", first: "online" });

describe("a model picked in a conversation", () => {
  it("takes the conversation to its place", () => {
    expect(picked(other, view())).toEqual({ answer_place: "prefer_online", online_model: "mistral|small" });
    expect(picked(null, view({ mode: "prefer_online", everywhere: "prefer_online" }))).toEqual({ answer_place: "prefer_local" });
  });

  it("says nothing of the place when it is already the one of all conversations", () => {
    expect(picked(other, view({ mode: "prefer_local", own: true, everywhere: "prefer_online" }))).toEqual({ answer_place: "", online_model: "mistral|small" });
    expect(picked(null, view({ mode: "prefer_online", own: true }))).toEqual({ answer_place: "" });
  });

  it("changes no place that already answers there", () => {
    expect(picked(null, view())).toEqual({});
    expect(picked(null, view({ mode: "local_only", everywhere: "local_only" }))).toEqual({});
    expect(picked(other, view({ mode: "online_only", everywhere: "online_only" }))).toEqual({ online_model: "mistral|small" });
  });

  it("is asked about for the next conversation too", () => {
    expect(nextPlace({})).toBe("/online/place");
    expect(nextPlace({ answer_place: "prefer_online", online_model: "a|b/c:free", num_predict: 512 })).toBe("/online/place?place=prefer_online&model=a%7Cb%2Fc%3Afree");
  });
});

describe("the other place, for one message", () => {
  it("is online when this machine answers, and here when an online model does", () => {
    expect(otherPlace(null, view(), "qwen")).toBe("online");
    expect(otherPlace(model, online, "qwen")).toBe("here");
  });

  it("does not exist without a model there, or against the choice of the person", () => {
    expect(otherPlace(null, view({ online: null }), "qwen")).toBe("");
    expect(otherPlace(null, view({ mode: "local_only" }), "qwen")).toBe("");
    expect(otherPlace(model, online, "")).toBe("");
    expect(otherPlace(model, view({ mode: "online_only", first: "online" }), "qwen")).toBe("");
    expect(otherPlace(null, null, "qwen")).toBe("");
  });
});

describe("what is said by the field", () => {
  it("why an online model that was asked for does not answer", () => {
    expect(placeNote(view({ mode: "prefer_online", first: "here", why: "project" }))).toBe("project");
    expect(placeNote(view({ mode: "online_only", first: "nowhere", online: null, why: "no_key" }))).toBe("no_key");
  });

  it("nothing when nothing was asked for, or when the card says it", () => {
    expect(placeNote(view({ online: null, why: "no_key" }))).toBe("");
    expect(placeNote(online)).toBe("");
    expect(placeNote(view({ mode: "online_only", first: "online", why: "budget" }))).toBe("");
  });
});
