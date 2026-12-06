
"""SQLite metadata repository for general documents (no file copying)."""

from datetime import datetime, timezone
from pathlib import Path
import json
import sqlite3

from .model import Document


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

            if version not in (0, 1, 2):
                raise ValueError(
                    f"Unsupported library DB version: {version}"
                )

            # Migrate atomically from v0/v1 to v2.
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

                self.conn.execute(
                    "PRAGMA user_version = 2"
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

    def add(self, document: Document) -> str:
        """Register a document; reject duplicate SHA-256."""

        if not isinstance(document, Document):
            raise TypeError('Expected a Document instance')

        payload = json.dumps(
            document.to_dict(),
            ensure_ascii=False,
        )
        timestamp = _now()

        try:
            with self.conn:
                self.conn.execute(
                    '''
                    INSERT INTO documents
                    (document_id, sha256, payload_json,
                     created_at, updated_at)
                    VALUES (?, ?, ?, ?, ?)
                    ''',
                    (
                        document.document_id,
                        document.file.sha256,
                        payload,
                        timestamp,
                        timestamp,
                    ),
                )

        except sqlite3.IntegrityError as error:
            row = self.conn.execute(
                'SELECT document_id FROM documents WHERE sha256 = ?',
                (document.file.sha256,),
            ).fetchone()

            if row is not None:
                raise DuplicateDocumentError(
                    row['document_id']
                ) from error

            raise ValueError(
                'Document ID already exists'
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
