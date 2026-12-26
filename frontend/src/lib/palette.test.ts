import { describe, expect, it } from "vitest";
import { AREAS } from "./areas";
import { iconOf, listEntries, PER_LIST, rank, score, settingEntries, SHOWN, type Groups, type PaletteEntry } from "./palette";
import { catalogue } from "./messages.all";
import { FIELDS, GROUP_PLACES } from "./settings";

const entry = (label: string, group = "Groupe", hidden?: string): PaletteEntry => ({ kind: "section", label, group, target: "#/" + label, hidden });

const GROUPS: Groups = {
  conversations: "Conversations",
  projects: "Projets",
  models: "Modèles",
  untitled: "Sans titre",
  useProject: (name) => "Travailler dans " + name,
  useModel: (name) => "Utiliser " + name,
};

describe("the icon of an entry", () => {
  it("is the one of its area for a screen and its parts, else of what it does", () => {
    const icon = (kind: PaletteEntry["kind"], target: string): string => iconOf({ kind, target });
    expect([icon("area", "#/map"), icon("section", "#/settings/safety"), icon("section", "#/models/measures")]).toEqual(["map", "settings", "models"]);
    expect(new Set(AREAS.map((area) => icon("area", "#/" + area.id))).size).toBe(AREAS.length);
    expect([icon("conversation", "#/chat/0123abcd"), icon("model", "model:a"), icon("action", "new"), icon("action", "queue"), icon("action", "theme:dark")]).toEqual(["chat", "models", "plus", "waiting", "dark"]);
  });
});

describe("palette: the settings", () => {
  const entries = settingEntries(GROUP_PLACES, FIELDS, (name) => (catalogue.en as Record<string, string>)["settings.f." + name], (address) => address);

  it("leads each setting to the one section that shows it", () => {
    for (const field of FIELDS) expect(entries.filter((entry) => entry.hidden === field.name), field.name).toHaveLength(1);
    expect(entries.find((entry) => entry.hidden === "temperature")).toMatchObject({ target: "#/settings/general", group: "#/settings/general" });
  });

  it("finds a setting by its label", () => {
    expect(rank(entries, "creativ")[0]?.hidden).toBe("temperature");
    for (const entry of entries) expect(entry.label, entry.hidden).toBeTruthy();
  });
});

describe("palette", () => {
  it("matches every word typed, without accents or case", () => {
    expect(score(entry("Sécurité des fichiers"), "SECURITE fich")).not.toBeNull();
    expect(score(entry("Sécurité des fichiers"), "securite reseau")).toBeNull();
    expect(score(entry("Mémoire", "Réglages"), "reglages")).toBe(3);
  });

  it("puts what starts the label first, then a word of it, then the inside, then the group", () => {
    const entries = [entry("Le thème sombre"), entry("Modèle thé"), entry("Thème clair"), entry("Autre", "thème")];
    expect(rank(entries, "thè").map((item) => item.label)).toEqual(["Thème clair", "Le thème sombre", "Modèle thé", "Autre"]);
  });

  it("keeps the given order within one rank and shows at most a screenful", () => {
    const many = Array.from({ length: 40 }, (_, index) => entry("Conversation " + index));
    expect(rank(many, "").map((item) => item.label).slice(0, 3)).toEqual(["Conversation 0", "Conversation 1", "Conversation 2"]);
    expect(rank(many, "conv")).toHaveLength(SHOWN);
  });

  it("finds a conversation by its id, never shown", () => {
    const entries = listEntries({ conversations: [{ id: "0000abcd", title: "Pompe" }], projects: [], models: [], currentProject: "", currentModel: "" }, GROUPS);
    expect(rank(entries, "abcd").map((item) => item.target)).toEqual(["#/chat/0000abcd"]);
  });

  it("offers the usable projects and the models but the one in use, and names a conversation with no title", () => {
    const entries = listEntries(
      {
        conversations: [{ id: "c1", title: "  " }],
        projects: [
          { id: "a", name: "Atelier", usable: true },
          { id: "b", name: "Bureau", usable: true },
          { id: "c", name: "Cave", usable: false },
        ],
        models: [{ name: "qwen3:8b" }, { name: "gemma3:4b" }],
        currentProject: "a",
        currentModel: "gemma3:4b",
      },
      GROUPS,
    );
    expect(entries.map((item) => [item.kind, item.label, item.target])).toEqual([
      ["conversation", "Sans titre", "#/chat/c1"],
      ["project", "Travailler dans Bureau", "project:b"],
      ["model", "Utiliser qwen3:8b", "model:qwen3:8b"],
    ]);
  });

  it("bounds each list read from Lutin", () => {
    const conversations = Array.from({ length: PER_LIST + 50 }, (_, index) => ({ id: "c" + index, title: "T" + index }));
    const entries = listEntries({ conversations, projects: [], models: [], currentProject: "", currentModel: "" }, GROUPS);
    expect(entries).toHaveLength(PER_LIST);
  });
});
