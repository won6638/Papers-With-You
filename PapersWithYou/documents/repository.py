
"""SQLite metadata repository for general documents (no file copying)."""

from datetime import datetime, timezone
from pathlib import Path
import json
import sqlite3

from .model import Document
from uuid import uuid4

class DuplicateDocumentError(ValueError):
    """A document with identical file bytes is already registered."""

    def __init__(self, existing_id):
        self.existing_id = existing_id
        super().__init__(f'Duplicate SHA-256: {existing_id}')


def _now():
    return datetime.now(timezone.utc).isoformat()

SYSTEM_COLLECTIONS = (
    ("type:research_paper", "연구 논문", "research_paper"),
    ("type:ebook", "전자책", "ebook"),
    ("type:technical_document", "기술문서", "technical_document"),
    ("type:official_document", "공식 문서", "official_document"),
    ("type:personal_document", "개인 문서", "personal_document"),
    ("type:other", "기타", "other"),
)

class DocumentRepository:
    """Manage Document metadata only, without touching original files."""
    def __init__(self, root):
        self.root = Path(root).expanduser().resolve()
        self.root.mkdir(parents=True, exist_ok=True)

        self.db_path = self.root / "library.sqlite3"
        self.conn = sqlite3.connect(self.db_path, timeout=10)
        self.conn.row_factory = sqlite3.Row

        try:
            self.conn.execute("PRAGMA foreign_keys = ON")

            version = self.conn.execute(
                "PRAGMA user_version"
            ).fetchone()[0]

            if version not in (0, 1, 2, 3, 4, 5, 6):
                raise ValueError(
                    f"Unsupported library DB version: {version}"
                )

            # Migrate atomically from an older schema to v3.
            with self.conn:
                self.conn.execute("BEGIN IMMEDIATE")

                self.conn.execute("""
                    CREATE TABLE IF NOT EXISTS documents (
                        document_id TEXT PRIMARY KEY,
                        sha256 TEXT NOT NULL UNIQUE,
                        payload_json TEXT NOT NULL,
                        created_at TEXT NOT NULL,
                        updated_at TEXT NOT NULL,
                        deleted_at TEXT
                    )
                """)

                self.conn.execute("""
                    CREATE TABLE IF NOT EXISTS collections (
                        collection_id TEXT PRIMARY KEY,
                        name TEXT NOT NULL UNIQUE COLLATE NOCASE,
                        rule_type TEXT,
                        rule_tag TEXT,
                        is_system INTEGER NOT NULL DEFAULT 0,
                        created_at TEXT NOT NULL
                    )
                """)

                self.conn.execute("""
                    CREATE TABLE IF NOT EXISTS collection_overrides (
                        collection_id TEXT NOT NULL,
                        document_id TEXT NOT NULL,
                        decision TEXT NOT NULL
                            CHECK(decision IN ('include', 'exclude')),

                        PRIMARY KEY (
                            collection_id,
                            document_id
                        ),

                        FOREIGN KEY (collection_id)
                            REFERENCES collections(collection_id)
                            ON DELETE CASCADE,

                        FOREIGN KEY (document_id)
                            REFERENCES documents(document_id)
                            ON DELETE CASCADE
                    )
                """)

                for collection_id, name, document_type in (
                    SYSTEM_COLLECTIONS
                ):
                    self.conn.execute("""
                        INSERT OR IGNORE INTO collections
                        (
                            collection_id,
                            name,
                            rule_type,
                            rule_tag,
                            is_system,
                            created_at
                        )
                        VALUES (?, ?, ?, NULL, 1, ?)
                    """, (
                        collection_id,
                        name,
                        document_type,
                        _now(),
                    ))


                # Foundation-2A: Logical document families.
                self.conn.execute("""
                    CREATE TABLE IF NOT EXISTS document_families (
                        family_id TEXT PRIMARY KEY,
                        created_at TEXT NOT NULL
                    )
                """)

                self.conn.execute("""
                    CREATE TABLE IF NOT EXISTS document_versions (
                        document_id TEXT PRIMARY KEY,
                        family_id TEXT NOT NULL,
                        version_number INTEGER NOT NULL
                            CHECK(version_number >= 1),
                        parent_document_id TEXT,
                        change_note TEXT NOT NULL DEFAULT '',
                        created_at TEXT NOT NULL,

                        UNIQUE(family_id, version_number),

                        FOREIGN KEY(document_id)
                            REFERENCES documents(document_id),

                        FOREIGN KEY(family_id)
                            REFERENCES document_families(family_id),

                        FOREIGN KEY(parent_document_id)
                            REFERENCES documents(document_id)
                    )
                """)

                self.conn.execute("""
                    CREATE INDEX IF NOT EXISTS
                    idx_document_versions_family
                    ON document_versions(
                        family_id, version_number
                    )
                """)

                # Existing documents become independent v1 records.
                # Their Document IDs, JSON and PDF files are unchanged.
                if version < 3:
                    existing = self.conn.execute("""
                        SELECT document_id, created_at
                        FROM documents
                    """).fetchall()

                    for row in existing:
                        family_id = (
                            "fam-" + row["document_id"][4:]
                        )

                        self.conn.execute("""
                            INSERT INTO document_families
                            (family_id, created_at)
                            VALUES (?, ?)
                        """, (
                            family_id,
                            row["created_at"],
                        ))

                        self.conn.execute("""
                            INSERT INTO document_versions
                            (
                                document_id,
                                family_id,
                                version_number,
                                parent_document_id,
                                change_note,
                                created_at
                            )
                            VALUES (?, ?, 1, NULL, '', ?)
                        """, (
                            row["document_id"],
                            family_id,
                            row["created_at"],
                        ))


                # Foundation-3A: Projects and version references.
                self.conn.execute("""
                    CREATE TABLE IF NOT EXISTS projects (
                        project_id TEXT PRIMARY KEY,
                        name TEXT NOT NULL,
                        description TEXT NOT NULL DEFAULT '',
                        auto_latest INTEGER NOT NULL DEFAULT 1
                            CHECK(auto_latest IN (0, 1)),
                        status TEXT NOT NULL DEFAULT 'active'
                            CHECK(status IN ('active', 'completed')),
                        created_at TEXT NOT NULL,
                        updated_at TEXT NOT NULL,
                        completed_at TEXT
                    )
                """)

                self.conn.execute("""
                    CREATE TABLE IF NOT EXISTS project_documents (
                        project_id TEXT NOT NULL,
                        family_id TEXT NOT NULL,
                        mode TEXT NOT NULL
                            CHECK(mode IN ('auto','manual','pinned')),
                        selected_document_id TEXT,
                        created_at TEXT NOT NULL,
                        updated_at TEXT NOT NULL,

                        PRIMARY KEY(project_id, family_id),

                        CHECK (
                            (mode='auto'
                             AND selected_document_id IS NULL)
                            OR
                            (mode IN ('manual','pinned')
                             AND selected_document_id IS NOT NULL)
                        ),

                        FOREIGN KEY(project_id)
                            REFERENCES projects(project_id),

                        FOREIGN KEY(family_id)
                            REFERENCES document_families(family_id),

                        FOREIGN KEY(selected_document_id)
                            REFERENCES documents(document_id)
                    )
                """)

                self.conn.execute("""
                    CREATE TABLE IF NOT EXISTS audit_events (
                        event_id INTEGER PRIMARY KEY AUTOINCREMENT,
                        entity_kind TEXT NOT NULL,
                        entity_id TEXT NOT NULL,
                        action TEXT NOT NULL,
                        payload_json TEXT NOT NULL,
                        created_at TEXT NOT NULL
                    )
                """)

                self.conn.execute("""
                    CREATE INDEX IF NOT EXISTS idx_project_audit
                    ON audit_events(entity_kind, entity_id, event_id)
                """)

                self.conn.execute("""
                    CREATE TABLE IF NOT EXISTS project_requirements (
                        requirement_id TEXT PRIMARY KEY,
                        project_id TEXT NOT NULL,

                        title TEXT NOT NULL,
                        description TEXT NOT NULL DEFAULT '',
                        completion_criteria TEXT NOT NULL DEFAULT '',

                        status TEXT NOT NULL DEFAULT 'todo'
                            CHECK (
                                status IN (
                                    'todo',
                                    'in_progress',
                                    'done',
                                    'archived'
                                )
                            ),

                        created_at TEXT NOT NULL,
                        updated_at TEXT NOT NULL,

                        FOREIGN KEY(project_id)
                            REFERENCES projects(project_id)
                            ON DELETE RESTRICT
                    )
                """)

                self.conn.execute("""
                    CREATE INDEX IF NOT EXISTS
                    idx_project_requirements_project
                    ON project_requirements(project_id, status)
                """)


                # Foundation-4B: Requirement document references.

                self.conn.execute("""
                    CREATE UNIQUE INDEX IF NOT EXISTS
                    idx_project_requirements_identity
                    ON project_requirements(
                        project_id,
                        requirement_id
                    )
                """)

                self.conn.execute("""
                    CREATE TABLE IF NOT EXISTS
                    requirement_documents (
                        project_id TEXT NOT NULL,
                        requirement_id TEXT NOT NULL,
                        family_id TEXT NOT NULL,

                        created_at TEXT NOT NULL,

                        PRIMARY KEY (
                            project_id,
                            requirement_id,
                            family_id
                        ),

                        FOREIGN KEY (
                            project_id,
                            requirement_id
                        )
                        REFERENCES project_requirements (
                            project_id,
                            requirement_id
                        )
                        ON DELETE RESTRICT,

                        FOREIGN KEY (
                            project_id,
                            family_id
                        )
                        REFERENCES project_documents (
                            project_id,
                            family_id
                        )
                        ON DELETE RESTRICT
                    )
                """)

                self.conn.execute("""
                    CREATE INDEX IF NOT EXISTS
                    idx_requirement_documents_project_family
                    ON requirement_documents(
                        project_id,
                        family_id
                    )
                """)

                self.conn.execute(
                    "PRAGMA user_version = 6"
                )



        except Exception:
            self.conn.close()
            raise

    def close(self):
        self.conn.close()

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_value, traceback):
        self.close()

    def add(
        self,
        document: Document,
        *,
        parent_document_id=None,
        change_note="",
    ) -> str:
        """Register a document or append a new document version."""

        if not isinstance(document, Document):
            raise TypeError("Expected a Document instance")

        if (
            not isinstance(change_note, str)
            or len(change_note) > 1000
        ):
            raise ValueError("Invalid change note")

        if parent_document_id is not None and (
            not isinstance(parent_document_id, str)
            or not parent_document_id
        ):
            raise ValueError("Invalid parent document ID")

        payload = json.dumps(
            document.to_dict(),
            ensure_ascii=False,
        )

        timestamp = _now()

        try:
            with self.conn:
                self.conn.execute("BEGIN IMMEDIATE")

                if parent_document_id is None:
                    # A newly imported independent document.
                    family_id = (
                        "fam-" + document.document_id[4:]
                    )
                    version_number = 1

                else:
                    # A new version of an existing document.
                    parent = self.conn.execute("""
                        SELECT
                            v.family_id,
                            v.version_number,
                            d.deleted_at
                        FROM document_versions AS v
                        JOIN documents AS d
                            ON d.document_id = v.document_id
                        WHERE v.document_id = ?
                    """, (
                        parent_document_id,
                    )).fetchone()

                    if parent is None:
                        raise KeyError(
                            "Parent document does not exist"
                        )

                    if parent["deleted_at"] is not None:
                        raise ValueError(
                            "Cannot revise a deleted document"
                        )

                    family_id = parent["family_id"]

                    latest = self.conn.execute("""
                        SELECT MAX(version_number)
                        FROM document_versions
                        WHERE family_id = ?
                    """, (
                        family_id,
                    )).fetchone()[0]

                    # Linear history first. Branching comes later.
                    if parent["version_number"] != latest:
                        raise ValueError(
                            "Only the latest version can be revised"
                        )

                    version_number = latest + 1

                self.conn.execute("""
                    INSERT INTO documents
                    (
                        document_id,
                        sha256,
                        payload_json,
                        created_at,
                        updated_at
                    )
                    VALUES (?, ?, ?, ?, ?)
                """, (
                    document.document_id,
                    document.file.sha256,
                    payload,
                    timestamp,
                    timestamp,
                ))

                if parent_document_id is None:
                    self.conn.execute("""
                        INSERT INTO document_families
                        (family_id, created_at)
                        VALUES (?, ?)
                    """, (
                        family_id,
                        timestamp,
                    ))

                self.conn.execute("""
                    INSERT INTO document_versions
                    (
                        document_id,
                        family_id,
                        version_number,
                        parent_document_id,
                        change_note,
                        created_at
                    )
                    VALUES (?, ?, ?, ?, ?, ?)
                """, (
                    document.document_id,
                    family_id,
                    version_number,
                    parent_document_id,
                    change_note,
                    timestamp,
                ))


                # A revision inherits the parent's user decisions
                # about Collection membership.
                if parent_document_id is not None:
                    self.conn.execute("""
                        INSERT INTO collection_overrides
                        (collection_id, document_id, decision)
                        SELECT collection_id, ?, decision
                        FROM collection_overrides
                        WHERE document_id = ?
                    """, (
                        document.document_id,
                        parent_document_id,
                    ))


        except sqlite3.IntegrityError as error:
            row = self.conn.execute(
                "SELECT document_id FROM documents "
                "WHERE sha256 = ?",
                (document.file.sha256,),
            ).fetchone()

            if row is not None:
                raise DuplicateDocumentError(
                    row["document_id"]
                ) from error

            raise ValueError(
                "Document ID or version already exists"
            ) from error

        return document.document_id


    def get(
        self,
        document_id: str,
        *,
        include_deleted=False,
    ) -> Document | None:

        clause = (
            '' if include_deleted
            else ' AND deleted_at IS NULL'
        )

        row = self.conn.execute(
            'SELECT payload_json FROM documents '
            'WHERE document_id = ?' + clause,
            (document_id,),
        ).fetchone()

        if row is None:
            return None

        return Document.from_dict(
            json.loads(row['payload_json'])
        )

    def find_by_sha256(
        self,
        sha256: str,
        *,
        include_deleted=True,
    ) -> Document | None:

        clause = (
            '' if include_deleted
            else ' AND deleted_at IS NULL'
        )

        row = self.conn.execute(
            'SELECT payload_json FROM documents '
            'WHERE sha256 = ?' + clause,
            (sha256,),
        ).fetchone()

        if row is None:
            return None

        return Document.from_dict(
            json.loads(row['payload_json'])
        )

    def list_documents(
        self,
        *,
        limit=100,
        include_deleted=False,
    ) -> list[Document]:

        if type(limit) is not int or not 1 <= limit <= 1000:
            raise ValueError(
                'limit must be an integer in 1..1000'
            )

        clause = (
            '' if include_deleted
            else 'WHERE deleted_at IS NULL'
        )

        rows = self.conn.execute(
            f'SELECT payload_json FROM documents {clause} '
            'ORDER BY created_at DESC, document_id DESC LIMIT ?',
            (limit,),
        ).fetchall()

        return [
            Document.from_dict(json.loads(row['payload_json']))
            for row in rows
        ]

    def update_metadata(
        self,
        document_id,
        name,
        value,
        *,
        method,
        evidence=None,
    ) -> bool:
        """Update metadata while preserving user overrides."""

        with self.conn:
            self.conn.execute('BEGIN IMMEDIATE')

            row = self.conn.execute(
                '''
                SELECT payload_json FROM documents
                WHERE document_id = ?
                  AND deleted_at IS NULL
                ''',
                (document_id,),
            ).fetchone()

            if row is None:
                raise KeyError(
                    f'No active document: {document_id}'
                )

            document = Document.from_dict(
                json.loads(row['payload_json'])
            )

            changed = document.update_metadata(
                name,
                value,
                method=method,
                evidence=evidence,
            )

            if changed:
                self.conn.execute(
                    '''
                    UPDATE documents
                    SET payload_json = ?, updated_at = ?
                    WHERE document_id = ?
                    ''',
                    (
                        json.dumps(
                            document.to_dict(),
                            ensure_ascii=False,
                        ),
                        _now(),
                        document_id,
                    ),
                )

            return changed

    def soft_delete(self, document_id) -> bool:
        """Hide a record without deleting metadata or files."""

        timestamp = _now()

        with self.conn:
            cursor = self.conn.execute(
                '''
                UPDATE documents
                SET deleted_at = ?, updated_at = ?
                WHERE document_id = ?
                  AND deleted_at IS NULL
                ''',
                (timestamp, timestamp, document_id),
            )

        return cursor.rowcount == 1

    def restore(self, document_id) -> bool:
        """Restore a previously hidden document."""

        with self.conn:
            cursor = self.conn.execute(
                '''
                UPDATE documents
                SET deleted_at = NULL, updated_at = ?
                WHERE document_id = ?
                  AND deleted_at IS NOT NULL
                ''',
                (_now(), document_id),
            )

        return cursor.rowcount == 1


    def get_version_info(self, document_id):
        """Return the version identity of one document."""

        row = self.conn.execute("""
            SELECT
                document_id,
                family_id,
                version_number,
                parent_document_id,
                change_note,
                created_at
            FROM document_versions
            WHERE document_id = ?
        """, (
            document_id,
        )).fetchone()

        return dict(row) if row is not None else None

    def list_document_versions(self, document_id):
        """List every version in the document's family."""

        info = self.get_version_info(document_id)

        if info is None:
            raise KeyError(
                f"Unknown document: {document_id}"
            )

        rows = self.conn.execute("""
            SELECT
                v.document_id,
                v.family_id,
                v.version_number,
                v.parent_document_id,
                v.change_note,
                v.created_at,
                d.sha256,
                d.deleted_at
            FROM document_versions AS v
            JOIN documents AS d
                ON d.document_id = v.document_id
            WHERE v.family_id = ?
            ORDER BY v.version_number
        """, (
            info["family_id"],
        )).fetchall()

        return [dict(row) for row in rows]
