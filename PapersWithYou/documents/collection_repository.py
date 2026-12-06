
"""Collections: rule-based groups plus explicit user overrides."""

import json
import sqlite3
from uuid import uuid4

from .model import DOCUMENT_TYPES, Document
from .repository import DocumentRepository


UNKNOWN_COLLECTION_ID = "unknown"


class CollectionRepository:
    """Read/write collections using an existing DocumentRepository."""

    def __init__(self, document_repo):
        if not isinstance(document_repo, DocumentRepository):
            raise TypeError(
                "document_repo must be DocumentRepository"
            )

        self.repo = document_repo
        self.db = document_repo.conn

    def _rows(self):
        return [
            dict(row)
            for row in self.db.execute(
                "SELECT * FROM collections "
                "ORDER BY is_system DESC, name COLLATE NOCASE"
            )
        ]

    def _get(self, collection_id):
        if collection_id == UNKNOWN_COLLECTION_ID:
            raise ValueError(
                "Unknown is a virtual collection"
            )

        row = self.db.execute(
            "SELECT * FROM collections WHERE collection_id = ?",
            (collection_id,),
        ).fetchone()

        if row is None:
            raise KeyError(
                f"Collection not found: {collection_id}"
            )

        return dict(row)

    @staticmethod
    def _rule(document, collection):
        doc_type = collection["rule_type"]
        tag = collection["rule_tag"]

        # A collection without rules is manual-only.
        if doc_type is None and tag is None:
            return False

        if (
            doc_type is not None
            and document.document_type != doc_type
        ):
            return False

        if tag is not None and not any(
            item.casefold() == tag.casefold()
            for item in document.metadata.tags
        ):
            return False

        return True

    def _effective_ids(self, document, collections):
        overrides = {
            row["collection_id"]: row["decision"]
            for row in self.db.execute(
                "SELECT collection_id, decision "
                "FROM collection_overrides "
                "WHERE document_id = ?",
                (document.document_id,),
            )
        }

        ids = []

        for collection in collections:
            cid = collection["collection_id"]
            decision = overrides.get(cid)

            if decision == "include" or (
                decision is None
                and self._rule(document, collection)
            ):
                ids.append(cid)

        return ids or [UNKNOWN_COLLECTION_ID]

    @staticmethod
    def _name(value):
        if not isinstance(value, str):
            raise ValueError(
                "Collection name must be a string"
            )

        result = value.strip()

        if not result or len(result) > 120:
            raise ValueError(
                "Collection name length must be 1..120"
            )

        if result.casefold() == "unknown":
            raise ValueError("Unknown is reserved")

        return result

    @staticmethod
    def _rules(document_type, tag):
        if (
            document_type is not None
            and document_type not in DOCUMENT_TYPES
        ):
            raise ValueError(
                "Unsupported document type"
            )

        if tag is not None:
            if (
                not isinstance(tag, str)
                or not tag.strip()
                or len(tag) > 120
            ):
                raise ValueError("Invalid tag rule")

            tag = tag.strip()

        return document_type, tag

    def list_collections(self):
        collections = self._rows()

        return [
            {
                "collection_id": row["collection_id"],
                "name": row["name"],
                "rule_type": row["rule_type"],
                "rule_tag": row["rule_tag"],
                "is_system": bool(row["is_system"]),
            }
            for row in collections
        ] + [{
            "collection_id": UNKNOWN_COLLECTION_ID,
            "name": "Unknown",
            "rule_type": None,
            "rule_tag": None,
            "is_system": True,
        }]

    def create_collection(
        self,
        name,
        *,
        document_type=None,
        tag=None,
    ):
        name = self._name(name)
        document_type, tag = self._rules(
            document_type, tag
        )

        cid = "col-" + uuid4().hex

        try:
            with self.db:
                self.db.execute(
                    "INSERT INTO collections "
                    "(collection_id, name, rule_type, "
                    "rule_tag, is_system, created_at) "
                    "VALUES (?, ?, ?, ?, 0, datetime('now'))",
                    (cid, name, document_type, tag),
                )

        except sqlite3.IntegrityError as error:
            raise ValueError(
                "Collection name already exists"
            ) from error

        return cid

    def set_rule(
        self,
        collection_id,
        *,
        document_type=None,
        tag=None,
    ):
        collection = self._get(collection_id)

        if collection["is_system"]:
            raise ValueError(
                "Cannot change a system collection rule"
            )

        document_type, tag = self._rules(
            document_type, tag
        )

        with self.db:
            self.db.execute(
                "UPDATE collections "
                "SET rule_type = ?, rule_tag = ? "
                "WHERE collection_id = ?",
                (document_type, tag, collection_id),
            )

    def rename_collection(self, collection_id, name):
        collection = self._get(collection_id)

        if collection["is_system"]:
            raise ValueError(
                "Cannot rename a system collection"
            )

        try:
            with self.db:
                self.db.execute(
                    "UPDATE collections SET name = ? "
                    "WHERE collection_id = ?",
                    (self._name(name), collection_id),
                )

        except sqlite3.IntegrityError as error:
            raise ValueError(
                "Collection name already exists"
            ) from error

    def delete_collection(self, collection_id):
        collection = self._get(collection_id)

        if collection["is_system"]:
            raise ValueError(
                "Cannot delete a system collection"
            )

        with self.db:
            self.db.execute(
                "DELETE FROM collections "
                "WHERE collection_id = ?",
                (collection_id,),
            )

    def _set_membership(
        self,
        collection_id,
        document_id,
        decision,
    ):
        self._get(collection_id)

        if self.repo.get(document_id) is None:
            raise KeyError(
                f"Active document not found: {document_id}"
            )

        with self.db:
            self.db.execute(
                "INSERT INTO collection_overrides "
                "(collection_id, document_id, decision) "
                "VALUES (?, ?, ?) "
                "ON CONFLICT(collection_id, document_id) "
                "DO UPDATE SET decision = excluded.decision",
                (collection_id, document_id, decision),
            )

    def add_document(self, collection_id, document_id):
        self._set_membership(
            collection_id,
            document_id,
            "include",
        )

    def remove_document(self, collection_id, document_id):
        """Remove membership, never the PDF itself."""
        self._set_membership(
            collection_id,
            document_id,
            "exclude",
        )

    def reset_override(self, collection_id, document_id):
        """Remove the user's decision and reapply auto rules."""
        self._get(collection_id)

        if self.repo.get(document_id) is None:
            raise KeyError(
                f"Active document not found: {document_id}"
            )

        with self.db:
            self.db.execute(
                "DELETE FROM collection_overrides "
                "WHERE collection_id = ? AND document_id = ?",
                (collection_id, document_id),
            )

    def collections_for_document(self, document_id):
        document = self.repo.get(document_id)

        if document is None:
            raise KeyError(
                f"Active document not found: {document_id}"
            )

        return self._effective_ids(
            document,
            self._rows(),
        )

    def list_documents(
        self,
        collection_id,
        *,
        limit=1000,
    ):
        if type(limit) is not int or not 1 <= limit <= 1000:
            raise ValueError(
                "limit must be an integer in 1..1000"
            )

        if collection_id != UNKNOWN_COLLECTION_ID:
            self._get(collection_id)

        collections = self._rows()
        results = []

        cursor = self.db.execute(
            "SELECT payload_json FROM documents "
            "WHERE deleted_at IS NULL "
            "ORDER BY created_at DESC, document_id DESC"
        )

        for row in cursor:
            document = Document.from_dict(
                json.loads(row["payload_json"])
            )

            if collection_id in self._effective_ids(
                document, collections
            ):
                results.append(document)

                if len(results) >= limit:
                    break

        return results
