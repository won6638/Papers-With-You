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

    def update_project_details(
        self,
        project_id,
        *,
        name,
        description,
    ):
        """Update the project name and its overall goal."""

        if (
            not isinstance(name, str)
            or not 1 <= len(name.strip()) <= 160
        ):
            raise ValueError(
                "프로젝트 이름은 1~160자로 입력해 주세요."
            )

        if (
            not isinstance(description, str)
            or len(description) > 10000
        ):
            raise ValueError(
                "프로젝트 설명은 10,000자 이하여야 합니다."
            )

        name = name.strip()

        with self.db:
            self.db.execute("BEGIN IMMEDIATE")

            project = self._project(
                project_id,
                writable=True,
            )

            before = {
                "name": project["name"],
                "description": project["description"],
            }

            after = {
                "name": name,
                "description": description,
            }

            if before == after:
                return False

            self.db.execute(
                """
                UPDATE projects
                SET name = ?,
                    description = ?,
                    updated_at = ?
                WHERE project_id = ?
                """,
                (
                    name,
                    description,
                    _now(),
                    project_id,
                ),
            )

            self._log(
                project_id,
                "project.details_updated",
                {
                    "before": before,
                    "after": after,
                },
            )

        return True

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

    def remove_document(
        self,
        project_id,
        family_id,
    ):
        """Remove a project reference without deleting documents."""

        with self.db:
            self.db.execute("BEGIN IMMEDIATE")

            self._project(
                project_id,
                writable=True,
            )

            self._link(
                project_id,
                family_id,
            )

            used = self.db.execute(
                """
                SELECT COUNT(*)
                FROM requirement_documents
                WHERE project_id = ?
                    AND family_id = ?
                """,
                (
                    project_id,
                    family_id,
                ),
            ).fetchone()[0]

            if used > 0:
                raise ValueError(
                    f"이 문서는 {used}개의 요구사항에서 "
                    "참조 중입니다. "
                    "요구사항의 문서 연결을 먼저 해제해 주세요."
                )

            self.db.execute(
                """
                DELETE FROM project_documents
                WHERE project_id = ?
                    AND family_id = ?
                """,
                (
                    project_id,
                    family_id,
                ),
            )

            self._log(
                project_id,
                "project.document_removed",
                {
                    "family_id": family_id,
                },
            )

    @staticmethod
    def _validate_requirement(
        title,
        description,
        completion_criteria,
        status,
    ):
        if (
            not isinstance(title, str)
            or not 1 <= len(title.strip()) <= 200
        ):
            raise ValueError(
                "요구사항 제목은 1~200자로 입력해 주세요."
            )

        if (
            not isinstance(description, str)
            or len(description) > 20000
        ):
            raise ValueError(
                "요구사항 설명은 20,000자 이하여야 합니다."
            )

        if (
            not isinstance(completion_criteria, str)
            or len(completion_criteria) > 10000
        ):
            raise ValueError(
                "완료 기준은 10,000자 이하여야 합니다."
            )

        if status not in (
            "todo",
            "in_progress",
            "done",
            "archived",
        ):
            raise ValueError(
                "지원하지 않는 요구사항 상태입니다."
            )

        return {
            "title": title.strip(),
            "description": description,
            "completion_criteria": completion_criteria,
            "status": status,
        }

    def _requirement(
        self,
        project_id,
        requirement_id,
    ):
        row = self.db.execute(
            """
            SELECT *
            FROM project_requirements
            WHERE project_id = ?
                AND requirement_id = ?
            """,
            (
                project_id,
                requirement_id,
            ),
        ).fetchone()

        if row is None:
            raise KeyError(
                "해당 프로젝트에서 요구사항을 "
                "찾을 수 없습니다."
            )

        return dict(row)

    def create_requirement(
        self,
        project_id,
        title,
        *,
        description="",
        completion_criteria="",
    ):
        """Create a requirement belonging to a project."""

        values = self._validate_requirement(
            title,
            description,
            completion_criteria,
            "todo",
        )

        requirement_id = "req-" + uuid4().hex
        stamp = _now()

        with self.db:
            self.db.execute("BEGIN IMMEDIATE")

            self._project(
                project_id,
                writable=True,
            )

            self.db.execute(
                """
                INSERT INTO project_requirements (
                    requirement_id,
                    project_id,
                    title,
                    description,
                    completion_criteria,
                    status,
                    created_at,
                    updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    requirement_id,
                    project_id,
                    values["title"],
                    values["description"],
                    values["completion_criteria"],
                    values["status"],
                    stamp,
                    stamp,
                ),
            )

            self._log(
                project_id,
                "requirement.created",
                {
                    "requirement_id": requirement_id,
                    "after": values,
                },
            )

        return requirement_id

    def get_requirement(
        self,
        project_id,
        requirement_id,
    ):
        self._project(project_id)

        return self._requirement(
            project_id,
            requirement_id,
        )

    def list_requirements(
        self,
        project_id,
        *,
        include_archived=False,
    ):
        self._project(project_id)

        if type(include_archived) is not bool:
            raise TypeError(
                "include_archived must be bool"
            )

        if include_archived:
            rows = self.db.execute(
                """
                SELECT *
                FROM project_requirements
                WHERE project_id = ?
                ORDER BY created_at, requirement_id
                """,
                (project_id,),
            ).fetchall()

        else:
            rows = self.db.execute(
                """
                SELECT *
                FROM project_requirements
                WHERE project_id = ?
                    AND status != 'archived'
                ORDER BY created_at, requirement_id
                """,
                (project_id,),
            ).fetchall()

        return [dict(row) for row in rows]

    def update_requirement(
        self,
        project_id,
        requirement_id,
        *,
        title=None,
        description=None,
        completion_criteria=None,
        status=None,
    ):
        """Update specified fields and retain the audit history."""

        with self.db:
            self.db.execute("BEGIN IMMEDIATE")

            self._project(
                project_id,
                writable=True,
            )

            requirement = self._requirement(
                project_id,
                requirement_id,
            )

            before = {
                "title": requirement["title"],
                "description": requirement["description"],
                "completion_criteria": (
                    requirement["completion_criteria"]
                ),
                "status": requirement["status"],
            }

            changes = {
                "title": title,
                "description": description,
                "completion_criteria": completion_criteria,
                "status": status,
            }

            after = before.copy()

            for key, value in changes.items():
                if value is not None:
                    after[key] = value

            after = self._validate_requirement(
                **after
            )

            if before == after:
                return False

            self.db.execute(
                """
                UPDATE project_requirements
                SET title = ?,
                    description = ?,
                    completion_criteria = ?,
                    status = ?,
                    updated_at = ?
                WHERE project_id = ?
                    AND requirement_id = ?
                """,
                (
                    after["title"],
                    after["description"],
                    after["completion_criteria"],
                    after["status"],
                    _now(),
                    project_id,
                    requirement_id,
                ),
            )

            self._log(
                project_id,
                "requirement.updated",
                {
                    "requirement_id": requirement_id,
                    "before": before,
                    "after": after,
                },
            )

        return True

    def _writable_requirement(
        self,
        project_id,
        requirement_id,
    ):
        """Validate project and requirement write access."""

        self._project(
            project_id,
            writable=True,
        )

        requirement = self._requirement(
            project_id,
            requirement_id,
        )

        if requirement["status"] == "archived":
            raise ValueError(
                "보관된 요구사항은 수정할 수 없습니다. "
                "요구사항을 먼저 복원해 주세요."
            )

        return requirement

    def list_requirement_documents(
        self,
        project_id,
        requirement_id,
    ):
        """Resolve the current document references of a requirement."""

        with self.db:
            # Use one consistent read transaction.
            self.db.execute("BEGIN")

            self._project(project_id)

            self._requirement(
                project_id,
                requirement_id,
            )

            rows = self.db.execute(
                """
                SELECT
                    pd.*,
                    rd.created_at AS requirement_linked_at

                FROM requirement_documents AS rd

                JOIN project_documents AS pd
                    ON pd.project_id = rd.project_id
                    AND pd.family_id = rd.family_id

                WHERE rd.project_id = ?
                    AND rd.requirement_id = ?

                ORDER BY rd.created_at, rd.family_id
                """,
                (
                    project_id,
                    requirement_id,
                ),
            ).fetchall()

            results = []

            for row in rows:
                reference = self._resolved(
                    dict(row)
                )

                results.append({
                    **reference,
                    "requirement_id": requirement_id,
                    "linked_at": row[
                        "requirement_linked_at"
                    ],
                })

            return results

    def remove_requirement_document(
        self,
        project_id,
        requirement_id,
        family_id,
    ):
        """Remove only a requirement's document reference."""

        with self.db:
            self.db.execute("BEGIN IMMEDIATE")

            self._writable_requirement(
                project_id,
                requirement_id,
            )

            cursor = self.db.execute(
                """
                DELETE FROM requirement_documents
                WHERE project_id = ?
                    AND requirement_id = ?
                    AND family_id = ?
                """,
                (
                    project_id,
                    requirement_id,
                    family_id,
                ),
            )

            if cursor.rowcount != 1:
                raise KeyError(
                    "요구사항에 연결된 문서를 "
                    "찾을 수 없습니다."
                )

            self._log(
                project_id,
                "requirement.document_removed",
                {
                    "requirement_id": requirement_id,
                    "family_id": family_id,
                },
            )

    def add_requirement_document(
        self,
        project_id,
        requirement_id,
        family_id,
    ):
        """Connect an existing project document reference."""

        with self.db:
            self.db.execute("BEGIN IMMEDIATE")

            self._writable_requirement(
                project_id,
                requirement_id,
            )

            link = self._link(
                project_id,
                family_id,
            )

            reference = self._resolved(link)

            if reference["is_deleted"]:
                raise ValueError(
                    "삭제된 문서 버전은 연결할 수 없습니다."
                )

            existing = self.db.execute(
                """
                SELECT 1
                FROM requirement_documents
                WHERE project_id = ?
                    AND requirement_id = ?
                    AND family_id = ?
                """,
                (
                    project_id,
                    requirement_id,
                    family_id,
                ),
            ).fetchone()

            if existing is not None:
                raise ValueError(
                    "이미 연결된 문서입니다."
                )

            self.db.execute(
                """
                INSERT INTO requirement_documents (
                    project_id,
                    requirement_id,
                    family_id,
                    created_at
                )
                VALUES (?, ?, ?, ?)
                """,
                (
                    project_id,
                    requirement_id,
                    family_id,
                    _now(),
                ),
            )

            self._log(
                project_id,
                "requirement.document_added",
                {
                    "requirement_id": requirement_id,
                    "family_id": family_id,
                    "document_id": reference["document_id"],
                    "version_number": reference["version_number"],
                    "mode": reference["mode"],
                },
            )

        return {
            **reference,
            "requirement_id": requirement_id,
        }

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
