import { afterEach, describe, expect, it, vi } from "vitest";
import { ApiError, api } from "./api";
import { catalogue } from "./messages.all";
import { READ_ONLY_REFUSAL, refusalText, showsShellNote } from "./read_only";
import type { Status } from "./types";

const status = (readOnly: boolean | undefined): Status => ({ access: { level: "network", can_configure: false, read_only: readOnly } }) as Status;

describe("a device that only reads", () => {
  afterEach(() => vi.unstubAllGlobals());

  it("is told on every screen but the Chat, which says it where its composer would be", () => {
    for (const area of ["agents", "projects", "models", "settings"]) expect(showsShellNote(status(true), area)).toBe(true);
    expect(showsShellNote(status(true), "chat")).toBe(false);
  });

  it("is not told when it may write, when the server does not say, or before the status is read", () => {
    for (const area of ["chat", "settings"]) {
      expect(showsShellNote(status(false), area)).toBe(false);
      expect(showsShellNote(status(undefined), area)).toBe(false);
      expect(showsShellNote(null, area)).toBe(false);
    }
  });

  it("reads a refused change as the reason, in the language of the page, whatever the server wrote", () => {
    expect(refusalText(READ_ONLY_REFUSAL, "Cet appareil est en lecture seule : ...")).toBe(catalogue.en["readonly.refused"]);
    expect(refusalText("configurator", "Réservé.")).toBe("Réservé.");
    expect(refusalText("unknown", "")).toBe("");
  });

  it("has a sentence in both languages that names the reason and the way out", () => {
    for (const language of [catalogue.en, catalogue.fr]) {
      for (const key of ["readonly.note", "readonly.refused"] as const) {
        const sentence = language[key] ?? "";
        expect(sentence.length).toBeGreaterThan(40);
      }
      expect(language["readonly.computer_step"] ?? "").toMatch(/Machines › Devices and access|Machines › Appareils et accès/);
      expect(language["readonly.refused"]).toContain(language["readonly.how"]);
    }
    expect(catalogue.en["readonly.refused"]).toMatch(/refused/i);
    expect(catalogue.fr["readonly.refused"] ?? "").toMatch(/refusé/i);
  });

  it("makes the refusal of the server the error the screens show, and leaves the other refusals as the server wrote them", async () => {
    vi.stubGlobal("document", { querySelector: () => null, documentElement: { lang: "en" } }); // no page here: the token is read from a document that has none
    const refuse = (code: string, message: string) => vi.stubGlobal("fetch", async () => new Response(JSON.stringify({ error: { code, message } }), { status: 403 }));
    refuse("read_only_device", "Texte du serveur");
    const failure = (await api("POST", "/approval-rules", {}).catch((cause: unknown) => cause)) as ApiError;
    expect(failure).toBeInstanceOf(ApiError);
    expect(failure.code).toBe("read_only_device");
    expect(failure.message).toBe(catalogue.en["readonly.refused"]);
    refuse("configurator", "Réservé à l'ordinateur de Lutin.");
    expect(((await api("POST", "/approval-rules", {}).catch((cause: unknown) => cause)) as ApiError).message).toBe("Réservé à l'ordinateur de Lutin.");
  });
});
