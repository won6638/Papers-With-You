
"""Offline tests for the DocumentRepository."""

import sqlite3
import tempfile
import unittest
from pathlib import Path

from PapersWithYou.documents.model import Document
from PapersWithYou.documents.repository import (
    DocumentRepository,
    DuplicateDocumentError,
)


class RepositoryTests(unittest.TestCase):

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)

        self.root = Path(self.temp.name) / 'library'
        self.repo = DocumentRepository(self.root)
        self.addCleanup(self.repo.close)

    def make_doc(self, hash_char='a'):
        return Document.new(
            'Guide.pdf',
            hash_char * 64,
            1024,
        )

    def test_add_and_get(self):
        doc = self.make_doc()

        self.assertEqual(
            self.repo.add(doc),
            doc.document_id,
        )

        self.assertEqual(
            self.repo.get(doc.document_id).to_dict(),
            doc.to_dict(),
        )

    def test_persists_after_reopen(self):
        doc = self.make_doc()
        self.repo.add(doc)

        with DocumentRepository(self.root) as reopened:
            self.assertEqual(
                reopened.get(doc.document_id).metadata.title,
                'Guide',
            )

    def test_duplicate_hash_rejected(self):
        first = self.make_doc()
        second = self.make_doc()

        self.repo.add(first)

        with self.assertRaises(DuplicateDocumentError) as cm:
            self.repo.add(second)

        self.assertEqual(
            cm.exception.existing_id,
            first.document_id,
        )

        self.assertEqual(
            len(self.repo.list_documents()),
            1,
        )

    def test_find_by_sha256(self):
        doc = self.make_doc()

        self.assertIsNone(
            self.repo.find_by_sha256(doc.file.sha256)
        )

        self.repo.add(doc)

        self.assertEqual(
            self.repo.find_by_sha256(
                doc.file.sha256
            ).document_id,
            doc.document_id,
        )

    def test_metadata_user_override(self):
        doc = self.make_doc()
        self.repo.add(doc)

        self.assertTrue(
            self.repo.update_metadata(
                doc.document_id,
                'title',
                '사용자 제목',
                method='user',
            )
        )

        self.assertFalse(
            self.repo.update_metadata(
                doc.document_id,
                'title',
                'AI 제목',
                method='local_ai',
            )
        )

        self.assertEqual(
            self.repo.get(doc.document_id).metadata.title,
            '사용자 제목',
        )

    def test_invalid_update_does_not_change_database(self):
        doc = self.make_doc()
        self.repo.add(doc)

        with self.assertRaises(ValueError):
            self.repo.update_metadata(
                doc.document_id,
                'creators',
                'bad',
                method='local_ai',
            )

        self.assertEqual(
            self.repo.get(doc.document_id).metadata.creators,
            [],
        )

    def test_soft_delete_restore(self):
        doc = self.make_doc()
        self.repo.add(doc)

        self.assertTrue(
            self.repo.soft_delete(doc.document_id)
        )

        self.assertIsNone(
            self.repo.get(doc.document_id)
        )

        self.assertEqual(
            len(self.repo.list_documents()),
            0,
        )

        self.assertIsNotNone(
            self.repo.get(
                doc.document_id,
                include_deleted=True,
            )
        )

        self.assertTrue(
            self.repo.restore(doc.document_id)
        )

        self.assertEqual(
            self.repo.get(doc.document_id).document_id,
            doc.document_id,
        )

    def test_list_limit_and_no_file_copy(self):
        self.repo.add(self.make_doc('a'))
        self.repo.add(self.make_doc('b'))

        self.assertEqual(
            len(self.repo.list_documents(limit=1)),
            1,
        )

        with self.assertRaises(ValueError):
            self.repo.list_documents(limit=0)

        self.assertFalse(
            (self.root / 'documents').exists()
        )

        self.assertTrue(
            (self.root / 'library.sqlite3').exists()
        )

    def test_reject_unknown_schema_version(self):
        self.repo.close()

        connection = sqlite3.connect(
            self.root / 'library.sqlite3'
        )

        try:
            connection.execute('PRAGMA user_version = 99')
            connection.commit()
        finally:
            connection.close()

        with self.assertRaises(ValueError):
            DocumentRepository(self.root)


if __name__ == '__main__':
    unittest.main()
