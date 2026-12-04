"""Projects, the unit of work (ADR 0029): a name, a main folder and optional extra ones, instructions, a model preset,
the secret ids it may use, and its conversations.

Tables (added by the migration M-4, `schema_migrations`):

- `projects`: id, name, created, instructions, preset (JSON), secret_ids (JSON list), archived.
- `project_folders`: project, path, main (1 for the main folder).
- `conversations.project`: the project of a conversation ('' : none, a quick chat).

A 1.x work folder becomes the project with the same id, so a conversation that kept its folder (`travail`) keeps it.
"""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime

from . import workspaces


def create_tables(connection: sqlite3.Connection) -> None:
    """The project tables and the column of the conversations, inside the caller's transaction (M-4)."""
    connection.execute(
        "CREATE TABLE IF NOT EXISTS projects (id TEXT PRIMARY KEY, name TEXT NOT NULL, created TEXT NOT NULL,"
        " instructions TEXT NOT NULL DEFAULT '', preset TEXT NOT NULL DEFAULT '{}',"
        " secret_ids TEXT NOT NULL DEFAULT '[]', archived INTEGER NOT NULL DEFAULT 0)"
    )
    connection.execute(
        "CREATE TABLE IF NOT EXISTS project_folders (project TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,"
        " path TEXT NOT NULL, main INTEGER NOT NULL DEFAULT 0, PRIMARY KEY (project, path))"
    )
    columns = [row[1] for row in connection.execute("PRAGMA table_info(conversations)")]
    if "project" not in columns:
        connection.execute("ALTER TABLE conversations ADD COLUMN project TEXT NOT NULL DEFAULT ''")
    connection.execute("CREATE INDEX IF NOT EXISTS conversations_by_project ON conversations (project, maj DESC)")


def import_workspaces(connection: sqlite3.Connection, cfg: dict) -> dict:
    """M-4: each work folder of config.json becomes a project (same id, its folder as the main one), and each
    conversation whose `travail` names one of them is linked to it. config.json is read, never written."""
    now = datetime.now().isoformat(timespec="seconds")
    made = 0
    for entry in workspaces.entries(cfg):
        if connection.execute("SELECT 1 FROM projects WHERE id = ?", (entry["id"],)).fetchone():
            continue
        connection.execute(
            "INSERT INTO projects (id, name, created) VALUES (?, ?, ?)", (entry["id"], entry["nom"], now)
        )
        connection.execute(
            "INSERT INTO project_folders (project, path, main) VALUES (?, ?, 1)", (entry["id"], entry["chemin"])
        )
        made += 1
    known = {ident for (ident,) in connection.execute("SELECT id FROM projects")}
    linked = 0
    for ident, fields in connection.execute("SELECT id, fields FROM conversations").fetchall():
        try:
            folder = json.loads(fields).get("travail")
        except (ValueError, AttributeError):
            continue
        if isinstance(folder, str) and folder in known:
            connection.execute("UPDATE conversations SET project = ? WHERE id = ?", (folder, ident))
            linked += 1
    return {"projects": made, "conversations_linked": linked}
