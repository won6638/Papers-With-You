"""SQLite-backed projects with version-aware document references.

Project references are stored per document family. AUTO resolves the latest
version dynamically; MANUAL/PINNED store an exact document_id. This module
never moves, modifies or deletes original PDF files.
"""

import json
from datetime import datetime, timezone
from uuid import uuid4

from PapersWithYou.documents.repository import DocumentRepository


def _now():
    return datetime.now(timezone.utc).isoformat()


class ProjectRepository:
    def __init__(self, document_repo: DocumentRepository):
        if not isinstance(document_repo, DocumentRepository):
            raise TypeError("Expected DocumentRepository")
        self.repo = document_repo
        self.db = document_repo.conn

    def _project(self, project_id, *, writable=False):
        row = self.db.execute(
            "SELECT * FROM projects WHERE project_id = ?",
            (project_id,),
        ).fetchone()
        if row is None:
            raise KeyError(f"Project not found: {project_id}")
        project = dict(row)
        project["auto_latest"] = bool(project["auto_latest"])
        if writable and project["status"] != "active":
            raise ValueError("Completed projects are read-only")
        return project

    def _link(self, project_id, family_id):
        row = self.db.execute(
            "SELECT * FROM project_documents "
            "WHERE project_id = ? AND family_id = ?",
            (project_id, family_id),
        ).fetchone()
        if row is None:
            raise KeyError("Document family is not linked to this project")
        return dict(row)

    def _document_info(self, document_id, *, family_id=None):
        if self.repo.get(document_id) is None:
            raise ValueError("Document version is missing or deleted")
        info = self.repo.get_version_info(document_id)
        if info is None:
            raise KeyError(f"Unknown version: {document_id}")
        if family_id is not None and info["family_id"] != family_id:
            raise ValueError("Document version belongs to another family")
        return info

    def _log(self, project_id, action, data):
        self.db.execute(
            "INSERT INTO audit_events "
            "(entity_kind, entity_id, action, payload_json, created_at) "
            "VALUES ('project', ?, ?, ?, ?)",
            (project_id, action, json.dumps(data, ensure_ascii=False), _now()),
        )

    def create_project(self, name, *, description="", auto_latest=True):
        if not isinstance(name, str) or not 1 <= len(name.strip()) <= 160:
            raise ValueError("Project name must contain 1..160 characters")
        if not isinstance(description, str) or len(description) > 10000:
            raise ValueError("Invalid project description")
        if type(auto_latest) is not bool:
            raise TypeError("auto_latest must be bool")

        project_id = "prj-" + uuid4().hex
        stamp = _now()
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            self.db.execute(
                "INSERT INTO projects "
                "(project_id, name, description, auto_latest, status, "
                "created_at, updated_at) VALUES (?, ?, ?, ?, 'active', ?, ?)",
                (project_id, name.strip(), description, int(auto_latest), stamp, stamp),
            )
            self._log(project_id, "project.created", {
                "name": name.strip(), "auto_latest": auto_latest,
            })
        return project_id

    def get_project(self, project_id):
        return self._project(project_id)

    def list_projects(self):
        rows = self.db.execute(
            "SELECT project_id FROM projects "
            "ORDER BY created_at DESC, project_id DESC"
        ).fetchall()
        return [self._project(row["project_id"]) for row in rows]

    def set_auto_latest(self, project_id, enabled):
        """Change the default for NEW document links, not existing links."""
        if type(enabled) is not bool:
            raise TypeError("enabled must be bool")
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            project = self._project(project_id, writable=True)
            if project["auto_latest"] == enabled:
                return False
            self.db.execute(
                "UPDATE projects SET auto_latest=?, updated_at=? "
                "WHERE project_id=?",
                (int(enabled), _now(), project_id),
            )
            self._log(project_id, "project.auto_latest_changed", {
                "before": project["auto_latest"], "after": enabled,
            })
        return True

    def complete_project(self, project_id):
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            self._project(project_id, writable=True)
            stamp = _now()
            self.db.execute(
                "UPDATE projects SET status='completed', "
                "completed_at=?, updated_at=? WHERE project_id=?",
                (stamp, stamp, project_id),
            )
            self._log(project_id, "project.completed", {})

    def reopen_project(self, project_id):
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            project = self._project(project_id)
            if project["status"] != "completed":
                raise ValueError("Project is not completed")
            self.db.execute(
                "UPDATE projects SET status='active', completed_at=NULL, "
                "updated_at=? WHERE project_id=?",
                (_now(), project_id),
            )
            self._log(project_id, "project.reopened", {})

    def add_document(self, project_id, document_id):
        """ON: AUTO; OFF: selected document_id becomes MANUAL."""
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            project = self._project(project_id, writable=True)
            info = self._document_info(document_id)
            family_id = info["family_id"]
            if self.db.execute(
                "SELECT 1 FROM project_documents "
                "WHERE project_id=? AND family_id=?",
                (project_id, family_id),
            ).fetchone():
                raise ValueError("Document family already linked")
            mode = "auto" if project["auto_latest"] else "manual"
            target_id = None if mode == "auto" else document_id
            stamp = _now()
            self.db.execute(
                "INSERT INTO project_documents "
                "(project_id, family_id, mode, selected_document_id, "
                "created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?)",
                (project_id, family_id, mode, target_id, stamp, stamp),
            )
            self._log(project_id, "project.document_added", {
                "family_id": family_id, "mode": mode,
                "selected_document_id": target_id,
            })
        return self.get_document_reference(project_id, family_id)

    def _resolved(self, link):
        if link["mode"] == "auto":
            row = self.db.execute(
                "SELECT v.document_id, v.version_number, d.deleted_at "
                "FROM document_versions v JOIN documents d "
                "ON d.document_id=v.document_id "
                "WHERE v.family_id=? ORDER BY v.version_number DESC LIMIT 1",
                (link["family_id"],),
            ).fetchone()
        else:
            row = self.db.execute(
                "SELECT v.document_id, v.version_number, d.deleted_at "
                "FROM document_versions v JOIN documents d "
                "ON d.document_id=v.document_id "
                "WHERE v.family_id=? AND v.document_id=?",
                (link["family_id"], link["selected_document_id"]),
            ).fetchone()
        if row is None:
            raise RuntimeError("Broken document version reference")
        return {
            "project_id": link["project_id"],
            "family_id": link["family_id"],
            "mode": link["mode"],
            "document_id": row["document_id"],
            "version_number": row["version_number"],
            "is_deleted": row["deleted_at"] is not None,
            "available_in_library": row["deleted_at"] is None,
        }

    def get_document_reference(self, project_id, family_id):
        self._project(project_id)
        return self._resolved(self._link(project_id, family_id))

    def list_document_references(self, project_id):
        self._project(project_id)
        rows = self.db.execute(
            "SELECT * FROM project_documents WHERE project_id=? "
            "ORDER BY created_at, family_id", (project_id,),
        ).fetchall()
        return [self._resolved(dict(row)) for row in rows]

    def select_version(self, project_id, family_id, document_id):
        """Explicitly select a version; becomes MANUAL regardless of defaults."""
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            self._project(project_id, writable=True)
            self._link(project_id, family_id)
            self._document_info(document_id, family_id=family_id)
            self.db.execute(
                "UPDATE project_documents "
                "SET mode='manual', selected_document_id=?, updated_at=? "
                "WHERE project_id=? AND family_id=?",
                (document_id, _now(), project_id, family_id),
            )
            self._log(project_id, "project.document_selected", {
                "family_id": family_id, "document_id": document_id,
            })
        return self.get_document_reference(project_id, family_id)

    def pin_document(self, project_id, family_id):
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            self._project(project_id, writable=True)
            link = self._link(project_id, family_id)
            if link["mode"] == "pinned":
                return self._resolved(link)
            current = self._resolved(link)
            if current["is_deleted"]:
                raise ValueError("Cannot pin a deleted document version")
            self.db.execute(
                "UPDATE project_documents "
                "SET mode='pinned', selected_document_id=?, updated_at=? "
                "WHERE project_id=? AND family_id=?",
                (current["document_id"], _now(), project_id, family_id),
            )
            self._log(project_id, "project.document_pinned", {
                "family_id": family_id,
                "document_id": current["document_id"],
            })
        return self.get_document_reference(project_id, family_id)

    def unpin_document(self, project_id, family_id):
        """Unpin ALWAYS switches this link to AUTO, even if project OFF."""
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            self._project(project_id, writable=True)
            link = self._link(project_id, family_id)
            if link["mode"] != "pinned":
                raise ValueError("Document is not pinned")
            self.db.execute(
                "UPDATE project_documents "
                "SET mode='auto', selected_document_id=NULL, updated_at=? "
                "WHERE project_id=? AND family_id=?",
                (_now(), project_id, family_id),
            )
            self._log(project_id, "project.document_unpinned", {
                "family_id": family_id, "from": link["selected_document_id"],
            })
        return self.get_document_reference(project_id, family_id)

    def remove_document(self, project_id, family_id):
        """Remove a reference from one project only; never delete any PDF."""
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            self._project(project_id, writable=True)
            self._link(project_id, family_id)
            self.db.execute(
                "DELETE FROM project_documents "
                "WHERE project_id=? AND family_id=?",
                (project_id, family_id),
            )
            self._log(project_id, "project.document_removed", {
                "family_id": family_id,
            })

    def list_events(self, project_id, *, limit=100):
        self._project(project_id)
        if type(limit) is not int or not 1 <= limit <= 1000:
            raise ValueError("limit must be an integer in 1..1000")
        rows = self.db.execute(
            "SELECT event_id, action, payload_json, created_at "
            "FROM audit_events WHERE entity_kind='project' AND entity_id=? "
            "ORDER BY event_id DESC LIMIT ?", (project_id, limit),
        ).fetchall()
        return [{
            "event_id": r["event_id"], "action": r["action"],
            "details": json.loads(r["payload_json"]),
            "created_at": r["created_at"],
        } for r in rows]
