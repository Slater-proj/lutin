// The files a conversation created, offered to the trash when it is deleted (GET /conversations/{id}/derived-files). Pure functions (tested in derived_files.test.ts).

export type DerivedFile = { path: string; state: "unchanged" | "changed" | "outside"; offered: boolean; size: number };

/** The files the server offers: the only ones that can be ticked. */
export function offered(files: DerivedFile[]): DerivedFile[] {
  return files.filter((file) => file.offered);
}

/** The ticks after one box is clicked. Nothing is ticked by default, and only an offered file can be ticked. */
export function toggled(files: DerivedFile[], ticked: string[], path: string, on: boolean): string[] {
  const rest = ticked.filter((entry) => entry !== path);
  return on && offered(files).some((file) => file.path === path) ? [...rest, path] : rest;
}

/** What the deletion sends: the ticked paths that are still offered, in the order of the list. `[]` means a plain deletion that touches no file. */
export function toTrash(files: DerivedFile[], ticked: string[]): string[] {
  return offered(files)
    .map((file) => file.path)
    .filter((path) => ticked.includes(path));
}
