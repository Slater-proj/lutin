import { beforeAll, describe, expect, it } from "vitest";
import { colon, frenchSpaces, loadTexts, quoted, translate } from "./messages";
import { catalogue } from "./messages.all";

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

describe("the spaces and the marks of each language", () => {
  it("keeps a French mark on the line of the word before it, and a quote on that of its first word", () => {
    expect(frenchSpaces("Tu veux ça ? « Oui », dit-il : va ; cours !")).toBe("Tu veux ça\u00a0? «\u00a0Oui\u00a0», dit-il\u00a0: va\u00a0; cours\u00a0!");
    expect([translate("fr", "percent", 8), translate("en", "percent", 8)]).toEqual(["8\u00a0%", "8%"]);
    expect(translate("fr", "chat.tokens", 1300, 24576)).toMatch(/^Contexte\u00a0: /);
  });

  it("touches neither an address, nor a time, nor code", () => {
    for (const text of ["http://127.0.0.1:8080", "à 14:05", "ton:agressif -> ignorer", "x != y", "/web :latest"]) expect(frenchSpaces(text)).toBe(text);
  });

  it("writes English with its own quotes and no space before a colon", () => {
    const wrong = Object.entries(catalogue.en).filter(([key, text]) => key !== "aux.invalid" && /[«»]|\S [:;!?](?=\s|$)/.test(text));
    expect(wrong).toEqual([]);
    expect([colon("Image", 3, "en"), colon("Image", 3, "fr")]).toEqual(["Image: 3", "Image\u00a0: 3"]);
    expect([quoted("Notes", "en"), quoted("Notes", "fr")]).toEqual(["“Notes”", "«\u00a0Notes\u00a0»"]);
  });

  it("writes a number as the language does, and a name as it is", () => {
    expect(translate("fr", "chat.speed", 54.2)).toBe("54,2 jetons par seconde");
    expect(translate("en", "chat.speed", 54.2)).toBe("54.2 tokens per second");
    expect(translate("fr", "chat.tokens", 1300, 24576).replace(/\s/g, " ")).toBe("Contexte : 1 300 jetons sur 24 576");
    expect(translate("en", "chat.tokens", 1300, 24576)).toContain("24,576");
    expect(translate("fr", "settings.range", 0.5, 64)).toBe("De 0,5 à 64");
    expect(translate("en", "apic.server_port", "11434")).toBe("Port 11434.");
  });
});
