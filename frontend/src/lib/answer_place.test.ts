import { describe, expect, it } from "vitest";
import { keepHere, keptHere, otherPlace, placeNote, startsWith, type PlaceView } from "./answer_place";

const model = { engine: "anthropic", name: "Claude", model: "big" };
const other = { engine: "mistral", name: "Mistral", model: "small" };
const view = (extra: Partial<PlaceView> = {}): PlaceView => ({ mode: "prefer_local", first: "here", online: model, why: "", ...extra });
const online = view({ mode: "prefer_online", first: "online" });

describe("where a conversation starts", () => {
  it("follows the choice made for every conversation", () => {
    expect(startsWith(null, false, view())).toBeNull();
    expect(startsWith(null, false, online)).toEqual(model);
    expect(startsWith(null, false, null)).toBeNull();
  });

  it("keeps what was chosen in the conversation", () => {
    expect(startsWith(other, false, online)).toEqual(other);
    expect(startsWith(null, true, online)).toBeNull();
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

it("remembers for this tab that a conversation came back here", () => {
  const kept = new Map<string, string>();
  const storage = { getItem: (key: string) => kept.get(key) ?? null, setItem: (key: string, value: string) => void kept.set(key, value), removeItem: (key: string) => void kept.delete(key) } as unknown as Storage;
  expect(keptHere(storage, "a")).toBe(false);
  keepHere(storage, "a", true);
  expect(keptHere(storage, "a")).toBe(true);
  expect(keptHere(storage, "b")).toBe(false);
  keepHere(storage, "a", false);
  expect(keptHere(storage, "a")).toBe(false);
  expect(keptHere(null, "a")).toBe(false);
});
