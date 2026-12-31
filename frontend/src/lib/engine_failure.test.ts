import { describe, expect, it } from "vitest";
import { engineFailure, offersOf } from "./engine_failure";
import { applyEvent, newTurn } from "./turn";

describe("an engine that could not start a model", () => {
  it("offers what the server named, in its order, and nothing it does not know", () => {
    const offers = offersOf({ reason: "memory", actions: ["free_memory", "from_the_future", "toString", "lighter_model"] });
    expect(offers.map((offer) => offer.href)).toEqual(["#/machines/health", "#/models/recommended"]);
  });

  it("reads details that are missing or badly shaped", () => {
    expect(engineFailure(undefined)).toEqual({ reason: "unknown", actions: [] });
    expect(engineFailure({ reason: 3, actions: ["update_engine", null] })).toEqual({ reason: "unknown", actions: ["update_engine"] });
  });

  it("is kept with the error of the turn", () => {
    const turn = applyEvent(newTurn(), { type: "error", error: { code: "engine_start_failed", message: "Too recent.", details: { reason: "architecture", actions: ["update_engine"] } } });
    expect(turn.blocks).toEqual([{ kind: "error", message: "Too recent.", engine: { reason: "architecture", actions: ["update_engine"] } }]);
  });
});
