// What a tool call is called on screen. The names of the tools are the ones the models are given (French, and never changed: the prompts and the
// evaluation depend on them); a person reads « Lire un fichier », in the language of the interface. A name that is not known (a tool of a
// connector, a tool of a later version) is shown as it is.
import { catalogue, language, type MessageKey } from "./messages";

/** The label of a tool in the language of the page, or its name when no label is written for it. */
export function toolLabel(name: string, lang: "en" | "fr" = language()): string {
  const key = ("tool.name." + name) as MessageKey;
  return (lang === "fr" ? catalogue.fr[key] : undefined) ?? catalogue.en[key] ?? name;
}

// The first of these arguments that holds a text says what the call is about: the file, the folder, the command, the search.
const ABOUT = ["chemin", "dossier", "commande", "requete", "url", "motif", "nom", "texte", "question", "titre", "noeud", "id"];
const LONGEST = 70;

/** A short « about what » for a tool call (« README.md », « npm test »), or "" when the arguments say nothing readable. */
export function toolAbout(args: unknown): string {
  if (!args || typeof args !== "object") return "";
  const record = args as Record<string, unknown>;
  for (const key of ABOUT) {
    const value = record[key];
    if (typeof value === "string" && value.trim()) {
      const line = value.trim().split(/\r?\n/)[0];
      return line.length > LONGEST ? line.slice(0, LONGEST - 1) + "…" : line;
    }
  }
  return "";
}
