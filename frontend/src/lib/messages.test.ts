import { beforeAll, describe, expect, it } from "vitest";
import { loadTexts, translate } from "./messages";

beforeAll(async () => {
  await loadTexts("fr");
  await loadTexts("en");
});

describe("a text and its values", () => {
  it("agrees with the number before « (s) »", () => {
    expect(translate("fr", "changes.summary", 1)).toBe("La dernière demande a modifié 1 fichier.");
    expect(translate("fr", "changes.summary", 3)).toBe("La dernière demande a modifié 3 fichiers.");
    expect(translate("fr", "projects.previous", 12, 1)).toContain("12 conversations, 1 skill.");
    expect(translate("fr", "docs.files", "1 234")).toBe("1 234 documents lus");
  });

  it("follows the rule of each language for zero", () => {
    expect(translate("fr", "changes.undone", 0)).toMatch(/^0 fichier /);
    expect(translate("en", "takeover.conversations", 0)).toBe("0 conversations");
    expect(translate("en", "takeover.conversations", 1)).toBe("1 conversation");
  });

  it("looks at the first number when none comes before, and never at a name", () => {
    expect(translate("fr", "git.commit", 2)).toBe("Commiter les 2 fichiers cochés");
    expect(translate("fr", "git.branch", "v2", 1)).toBe("Branche v2 · 1 fichier modifié");
  });

  it("leaves seconds, and a text without a number, as they are written", () => {
    expect(translate("fr", "bench.load")).toBe("Chargement (s)");
    expect(translate("fr", "changes.summary")).toContain("{} fichier(s)");
  });

  it("writes the values as they are, whatever they hold", () => {
    expect(translate("fr", "git.branch", "$& {}", 2)).toContain("Branche $& {} · 2 fichiers");
  });
});
