import { afterEach, describe, expect, it, vi } from "vitest";
import { api, ApiError } from "./api";

const answer = (): Response => new Response(JSON.stringify({ ok: true }), { status: 200 });

/** `fetch` replaced: each call takes the next result, an Error is a cut connection. */
function network(...results: (Response | Error)[]) {
  const asked = vi.fn((_path: string, _options: RequestInit) => {
    const next = results.shift();
    return next instanceof Response ? Promise.resolve(next) : Promise.reject(next ?? new TypeError("no more answers"));
  });
  vi.stubGlobal("fetch", asked);
  vi.stubGlobal("document", { querySelector: () => null });
  return asked;
}

afterEach(() => vi.unstubAllGlobals());

describe("a request whose connection is cut", () => {
  it("is asked once more when it only reads", async () => {
    const asked = network(new TypeError("cut"), answer());
    await expect(api("GET", "/status")).resolves.toEqual({ ok: true });
    expect(asked).toHaveBeenCalledTimes(2);
  });

  it("says the server cannot be reached after the second cut", async () => {
    const asked = network(new TypeError("cut"), new TypeError("cut"), answer());
    await expect(api("GET", "/status")).rejects.toMatchObject({ code: "unreachable" });
    expect(asked).toHaveBeenCalledTimes(2);
  });

  it("is never asked again when it changes something", async () => {
    const asked = network(new TypeError("cut"), answer());
    await expect(api("POST", "/models", {})).rejects.toBeInstanceOf(ApiError);
    expect(asked).toHaveBeenCalledTimes(1);
  });

  it("is not asked again when the server refused it", async () => {
    const asked = network(new Response(JSON.stringify({ error: { code: "offline", message: "" } }), { status: 409 }), answer());
    await expect(api("GET", "/models")).rejects.toMatchObject({ status: 409, code: "offline" });
    expect(asked).toHaveBeenCalledTimes(1);
  });
});
