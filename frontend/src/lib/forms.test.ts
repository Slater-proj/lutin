import { describe, expect, it } from "vitest";
import { answerOf, answers, missing, OTHER, startDrafts, type Form } from "./forms";

const FORM: Form = {
  id: "f1",
  titre: "Valider les ADR",
  intro: "",
  questions: [
    { id: "q1", question: "Garder SQLite ?", type: "oui_non", defaut: true, requis: true },
    { id: "q2", question: "Moteur", type: "choix", options: ["llama.cpp", "Ollama"], defaut: "Ollama", requis: true },
    { id: "q3", question: "Plateformes", type: "choix_multiple", options: ["Windows", "Linux", "macOS"], requis: true },
    { id: "q4", question: "Nom", type: "texte", requis: true },
    { id: "q5", question: "Remarques", type: "texte_long", requis: false },
  ],
};

describe("forms", () => {
  it("starts from what the model recommends", () => {
    const drafts = startDrafts(FORM);
    expect(drafts.q1.yes).toBe(true);
    expect(drafts.q2.choice).toBe("Ollama");
    expect(drafts.q3.picks).toEqual([]);
    expect(missing(FORM, drafts).map((q) => q.id)).toEqual(["q3", "q4"]);
  });

  it("sends only what is answered, in the shapes the server checks", () => {
    const drafts = startDrafts(FORM);
    drafts.q3.picks = ["macOS", "Windows"];
    drafts.q4.text = "  Lutin ";
    expect(missing(FORM, drafts)).toEqual([]);
    expect(answers(FORM, drafts)).toEqual({ q1: true, q2: "Ollama", q3: ["Windows", "macOS"], q4: "  Lutin " });
  });

  it("takes an answer of the person's own for a choice", () => {
    const drafts = startDrafts(FORM);
    drafts.q2.choice = OTHER;
    expect(answerOf(FORM.questions[1], drafts.q2)).toBeNull();
    drafts.q2.other = " vLLM ";
    expect(answerOf(FORM.questions[1], drafts.q2)).toBe("vLLM");
    drafts.q3.picks = ["Linux"];
    drafts.q3.other = "BSD";
    expect(answerOf(FORM.questions[2], drafts.q3)).toEqual(["Linux"]);
    drafts.q3.otherOn = true;
    expect(answerOf(FORM.questions[2], drafts.q3)).toEqual(["Linux", "BSD"]);
    drafts.q3.other = "Linux";
    expect(answerOf(FORM.questions[2], drafts.q3)).toEqual(["Linux"]);
  });

  it("a yes/no left empty and blank texts are no answer", () => {
    const drafts = startDrafts({ ...FORM, questions: FORM.questions.map((q) => ({ ...q, defaut: undefined })) });
    expect(answerOf(FORM.questions[0], drafts.q1)).toBeNull();
    drafts.q4.text = "   ";
    expect(answerOf(FORM.questions[3], drafts.q4)).toBeNull();
    drafts.q1.yes = false;
    expect(answerOf(FORM.questions[0], drafts.q1)).toBe(false);
  });
});
