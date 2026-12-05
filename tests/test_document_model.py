
"""Offline tests for the new common document model."""

import tempfile
import unittest
from pathlib import Path

from PapersWithYou.documents.model import Document


class DocumentModelTests(unittest.TestCase):

    def make_document(self):
        return Document.new(
            'My Guide.pdf',
            'a' * 64,
            1024,
        )

    def test_create(self):
        doc = self.make_document()

        self.assertEqual(
            doc.document_type,
            'unclassified',
        )

        self.assertEqual(
            doc.metadata.title,
            'My Guide',
        )

        self.assertTrue(
            doc.file.stored_path.startswith(
                f'documents/{doc.document_id}/'
            )
        )

        self.assertEqual(
            doc.provenance['title']['method'],
            'filename',
        )

    def test_json_roundtrip(self):
        doc = self.make_document()

        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / 'document.json'

            doc.save(target)
            loaded = Document.load(target)

            self.assertEqual(
                loaded.to_dict(),
                doc.to_dict(),
            )

    def test_ids_are_distinct(self):
        self.assertNotEqual(
            self.make_document().document_id,
            self.make_document().document_id,
        )

    def test_user_correction_wins(self):
        doc = self.make_document()

        self.assertTrue(
            doc.update_metadata(
                'title',
                '수정한 제목',
                method='user',
            )
        )

        self.assertFalse(
            doc.update_metadata(
                'title',
                'AI가 추측한 제목',
                method='local_ai',
            )
        )

        self.assertEqual(
            doc.metadata.title,
            '수정한 제목',
        )

    def test_reject_unsafe_path(self):
        doc = self.make_document()

        doc.file.stored_path = '../../secret.pdf'

        with self.assertRaises(ValueError):
            doc.validate()

    def test_reject_wrong_schema(self):
        data = self.make_document().to_dict()

        data['schema_version'] = 99

        with self.assertRaises(ValueError):
            Document.from_dict(data)

    def test_reject_bad_metadata(self):
        doc = self.make_document()

        with self.assertRaises(ValueError):
            doc.update_metadata(
                'creators',
                'not a list',
                method='local_ai',
            )

        self.assertEqual(
            doc.metadata.creators,
            [],
        )

    def test_arxiv_source(self):
        doc = Document.new(
            'paper.pdf',
            'b' * 64,
            512,
            document_type='research_paper',
            title='A Paper',
            source_kind='arxiv',
            source_ref='2601.00001v1',
        )

        self.assertEqual(
            doc.source.kind,
            'arxiv',
        )

        self.assertEqual(
            doc.provenance['title']['method'],
            'provider',
        )


if __name__ == '__main__':
    unittest.main()
