// The plan card (ADR 0032): the steps a person typed, one per line, as the server takes them.
import { firstCharacters } from "./format";

// Each non-empty line is a step; a leading « 1. », « 1) », « - » or « * » is dropped, as the person may keep the numbering.
export function editedSteps(text: string): string[] {
  return text
    .split("\n")
    .map((line) => line.replace(/^\s*(?:\d{1,2}[.)]|[-*•])\s+/, "").trim())
    .filter((line) => line.length > 0)
    .map((line) => firstCharacters(line, 240));
}
