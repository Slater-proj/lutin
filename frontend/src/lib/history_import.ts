// Bringing a history in from another assistant's data export (ChatGPT, Claude): the little the page decides. Pure functions, tested in history_import.test.ts.
// The file itself is read by the server (POST /conversations/import); the page only chooses how many conversations to keep.

/** The number the person typed for « only the latest N »: empty means all (0 for the server); anything else that is not a whole number above zero too. */
export function newestOf(text: string): number {
  const value = Number(text.trim());
  return Number.isInteger(value) && value > 0 ? value : 0;
}

/** The query the import is sent with: `?newest=N` only when a limit was typed. */
export function importQuery(newest: number): string {
  return newest > 0 ? `?newest=${newest}` : "";
}

/** The names of the sources found, in the person's words (the server names them `chatgpt` and `claude`). */
export function sourceNames(sources: string[]): string {
  const names: Record<string, string> = { chatgpt: "ChatGPT", claude: "Claude" };
  return sources.map((source) => names[source] ?? source).join(", ");
}
