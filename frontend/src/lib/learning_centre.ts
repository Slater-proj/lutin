// The skills and learning centre (V2 UI-003): the figures of its summary, read from the routes the skills screen already uses. Pure functions
// (tested in learning_centre.test.ts). A figure that could not be read is null: it is shown as unavailable, never as zero.

export type SkillSummary = { name: string; locked: boolean };
export type ProposalSummary = { kind: string };
export type InstalledSummary = { state: string };

export const SKILL_KINDS = ["skill_new", "skill_merge", "skill_archive"] as const;

/** How many skills there are and how many are locked (the model never changes a locked one). */
export function skillCounts(skills: SkillSummary[]): { total: number; locked: number } {
  return { total: skills.length, locked: skills.filter((skill) => skill.locked).length };
}

/** The proposals about skills that wait for a person, by kind: a new skill drafted, two duplicates to merge, an unused one to archive. */
export function waitingByKind(proposals: ProposalSummary[]): { total: number; created: number; merged: number; archived: number } {
  const count = (kind: string): number => proposals.filter((proposal) => proposal.kind === kind).length;
  const created = count("skill_new");
  const merged = count("skill_merge");
  const archived = count("skill_archive");
  return { total: created + merged + archived, created, merged, archived };
}

/** The skills from other people: how many are installed, and how many wait for a validation (just installed or updated, or files changed since
 *  the analysis). */
export function thirdPartyCounts(installed: InstalledSummary[]): { total: number; toValidate: number } {
  return { total: installed.length, toValidate: installed.filter((skill) => skill.state === "quarantine" || skill.state === "altered").length };
}

/** A figure for the page: the number, or « — » when it could not be read. */
export function shown(value: number | null): string {
  return value === null ? "—" : String(value);
}
