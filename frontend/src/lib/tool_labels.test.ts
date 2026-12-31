import { describe, expect, it } from "vitest";
import { catalogue } from "./messages.all";
import { toolAbout, toolLabel } from "./tool_labels";

// The tools of src/lutin/tool_table.py (TABLE): each one has a label in both languages (a tool added there must be added here).
const TOOLS = [
  "lister", "lire", "lire_plusieurs", "chercher", "trouver", "symboles", "calculer", "rappeler", "web_chercher", "web_lire", "voix_liste",
  "voix_transcrire", "comfy_modeles", "memoriser", "suivi", "taches", "ecrire", "modifier", "modifier_plusieurs", "creer_document", "executer",
  "commande_suivie", "apercu_page", "voix_parler", "voix_cloner", "musique_generer", "comfy_generer", "installer_module", "etat_outil",
  "mission_terminer", "mission_bloquee", "carte", "lire_source", "sous_question", "blender_scene", "blender_rendre", "blender_script",
  "demander", "aide_lutin", "suggerer_connecteur",
];

describe("the labels of the tools", () => {
  it("exist in both languages for every tool of the table, and say something else than the internal name", () => {
    for (const name of TOOLS) {
      expect(toolLabel(name, "en"), name).not.toBe(name);
      expect(toolLabel(name, "fr"), name).not.toBe(name);
      expect(catalogue.en[("tool.name." + name) as keyof typeof catalogue.en]).toBeTruthy();
    }
    expect(toolLabel("lire", "en")).toBe("Read a file");
    expect(toolLabel("lire", "fr")).toBe("Lire un fichier");
  });

  it("shows an unknown tool (a connector's) under its own name", () => {
    expect(toolLabel("github__create_issue", "en")).toBe("github__create_issue");
  });

  it("names what a call is about, short and on one line", () => {
    expect(toolAbout({ chemin: "README.md", debut: 1 })).toBe("README.md");
    expect(toolAbout({ commande: "npm test\nnpm run build" })).toBe("npm test");
    expect(toolAbout({ motif: "x".repeat(200) }).length).toBe(70);
    expect(toolAbout({ id: "conv:abc", debut: 0 })).toBe("conv:abc"); // the source read again
    expect(toolAbout({ n: 1 })).toBe("");
    expect(toolAbout(null)).toBe("");
    expect(toolAbout("text")).toBe("");
  });
});
