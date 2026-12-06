// The trash and the snapshots in the security overview (V2 SECURITY-004, EXECUTION-007): what the routes list, put in the order a person reads.
// Pure functions (tested in recovery.test.ts).

export interface TrashItem {
  id: string;
  path: string;
  size: number;
  deleted: number;
  reason: string;
  occupied: boolean;
}

export interface Snapshot {
  id: string;
  folder: string;
  label: string;
  reason: string;
  taken: number;
  partial: boolean;
  files: number;
  bytes: number;
}

/** The bytes the trash holds. */
export function trashBytes(items: Pick<TrashItem, "size">[]): number {
  return items.reduce((total, item) => total + (Number.isFinite(item.size) ? item.size : 0), 0);
}

/** The snapshots grouped by the folder they were taken of: the folder with the most recent snapshot first, and each group most recent first. */
export function snapshotsByFolder(snapshots: Snapshot[]): { folder: string; snapshots: Snapshot[] }[] {
  const groups = new Map<string, Snapshot[]>();
  for (const snapshot of snapshots) groups.set(snapshot.folder, [...(groups.get(snapshot.folder) ?? []), snapshot]);
  const newest = (list: Snapshot[]): number => Math.max(...list.map((snapshot) => snapshot.taken));
  return [...groups.entries()]
    .map(([folder, list]) => ({ folder, snapshots: [...list].sort((a, b) => b.taken - a.taken) }))
    .sort((a, b) => newest(b.snapshots) - newest(a.snapshots));
}

/** How many files a comparison with a snapshot finds different (added, changed or deleted since). */
export function changeCount(changes: { added: string[]; changed: string[]; deleted: string[] }): number {
  return changes.added.length + changes.changed.length + changes.deleted.length;
}
