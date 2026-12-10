// The form the model puts to the person (lutin.forms, 2.1): several questions answered at once. The server checks the form when the model asks and the
// answers when the person sends them; here, what the person is filling in (one draft per question) and the answers it makes. Everything the model wrote is
// plain text: shown as text, never as markup.

export type QuestionType = "choix" | "choix_multiple" | "texte" | "texte_long" | "oui_non";

export interface Question {
  id: string;
  question: string;
  type: QuestionType;
  options?: string[];
  defaut?: string | string[] | boolean;
  requis: boolean;
}

export interface Form {
  id: string;
  titre: string;
  intro: string;
  questions: Question[];
  /** « texte »: Lutin read the questions at the end of the answer (the model wrote them instead of asking with a form). */
  origine?: string;
}

/** What the person is filling in for one question. A choice may be an answer of their own (`other`), the way one answers a colleague. */
export interface Draft {
  choice: string;
  picks: string[];
  otherOn: boolean;
  other: string;
  text: string;
  yes: boolean | null;
}

/** The value of `choice` when the person writes their own answer. */
export const OTHER = "\u0000other";

export type Answer = string | string[] | boolean;

/** The drafts a form starts with: what the model recommends (`defaut`), else nothing chosen. */
export function startDrafts(form: Form): Record<string, Draft> {
  const drafts: Record<string, Draft> = {};
  for (const question of form.questions) {
    const given = question.defaut;
    drafts[question.id] = {
      choice: question.type === "choix" && typeof given === "string" ? given : "",
      picks: question.type === "choix_multiple" && Array.isArray(given) ? [...given] : [],
      otherOn: false,
      other: "",
      text: (question.type === "texte" || question.type === "texte_long") && typeof given === "string" ? given : "",
      yes: question.type === "oui_non" && typeof given === "boolean" ? given : null,
    };
  }
  return drafts;
}

/** The answer a draft makes, or null when the question is left empty. */
export function answerOf(question: Question, draft: Draft): Answer | null {
  switch (question.type) {
    case "oui_non":
      return draft.yes;
    case "choix": {
      const value = draft.choice === OTHER ? draft.other.trim() : draft.choice;
      return value || null;
    }
    case "choix_multiple": {
      const picks = (question.options ?? []).filter((option) => draft.picks.includes(option));
      const own = draft.otherOn ? draft.other.trim() : "";
      if (own && !picks.includes(own)) picks.push(own);
      return picks.length ? picks : null;
    }
    default:
      return draft.text.trim() ? draft.text : null;
  }
}

/** The questions that still need an answer, in the order of the form. */
export function missing(form: Form, drafts: Record<string, Draft>): Question[] {
  return form.questions.filter((question) => question.requis && answerOf(question, drafts[question.id]) === null);
}

/** The body of the answers sent to the server: the questions left empty are not sent. */
export function answers(form: Form, drafts: Record<string, Draft>): Record<string, Answer> {
  const out: Record<string, Answer> = {};
  for (const question of form.questions) {
    const value = answerOf(question, drafts[question.id]);
    if (value !== null) out[question.id] = value;
  }
  return out;
}
