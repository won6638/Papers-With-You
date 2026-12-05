
"""Offline tests for document library path settings."""

import json
import tempfile
import unittest
from pathlib import Path

from PapersWithYou.documents.settings import (
    get_library_root,
    set_library_root,
    open_document_repository,
)
from PapersWithYou.documents.model import Document


class SettingsTests(unittest.TestCase):

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)

        self.root = Path(self.temp.name)
        self.settings = (
            self.root / 'config' / 'settings.json'
        )

    def test_default_path(self):
        expected = self.root / 'config' / 'library'

        self.assertEqual(
            get_library_root(settings_path=self.settings),
            expected,
        )

        self.assertFalse(self.settings.exists())

    def test_select_empty_location_and_open(self):
        chosen = self.root / 'external' / 'my_library'

        result = set_library_root(
            chosen,
            settings_path=self.settings,
        )

        self.assertEqual(result, chosen)

        self.assertEqual(
            get_library_root(settings_path=self.settings),
            chosen,
        )

        with open_document_repository(
            settings_path=self.settings
        ) as repo:
            self.assertEqual(repo.root, chosen)
            self.assertTrue(repo.db_path.exists())

    def test_reject_nonempty_destination(self):
        target = self.root / 'busy'
        target.mkdir()

        (target / 'keep.txt').write_text('safe')

        with self.assertRaises(ValueError):
            set_library_root(
                target,
                settings_path=self.settings,
            )

        self.assertFalse(self.settings.exists())

    def test_block_switch_with_registered_documents(self):
        with open_document_repository(
            settings_path=self.settings
        ) as repo:
            doc = Document.new(
                'example.pdf',
                'a' * 64,
                1024,
            )
            repo.add(doc)

        with self.assertRaises(RuntimeError):
            set_library_root(
                self.root / 'new_library',
                settings_path=self.settings,
            )

    def test_block_switch_with_incomplete_import(self):
        current = get_library_root(
            settings_path=self.settings
        )

        staging = (
            current / 'documents' / '.import-incomplete'
        )
        staging.mkdir(parents=True)

        with self.assertRaises(RuntimeError):
            set_library_root(
                self.root / 'new_library',
                settings_path=self.settings,
            )

    def test_invalid_settings_version(self):
        self.settings.parent.mkdir(parents=True)

        self.settings.write_text(
            json.dumps({
                'schema_version': 99,
                'library_root': str(self.root),
            }),
            encoding='utf-8',
        )

        with self.assertRaises(ValueError):
            get_library_root(
                settings_path=self.settings
            )

    def test_reject_relative_path(self):
        with self.assertRaises(ValueError):
            set_library_root(
                'relative/library',
                settings_path=self.settings,
            )

    def test_switch_empty_existing_database(self):
        with open_document_repository(
            settings_path=self.settings
        ):
            pass

        chosen = self.root / 'new_library'

        set_library_root(
            chosen,
            settings_path=self.settings,
        )

        self.assertEqual(
            get_library_root(settings_path=self.settings),
            chosen,
        )
    
    def test_switch_back_to_previous_empty_library(self):
        original = get_library_root(
            settings_path=self.settings
        )

        # Create a valid but empty library.
        with open_document_repository(
            settings_path=self.settings
        ):
            pass

        other = self.root / 'other_library'

        set_library_root(
            other,
            settings_path=self.settings,
        )

        result = set_library_root(
            original,
            settings_path=self.settings,
        )

        self.assertEqual(result, original)

        with open_document_repository(
            settings_path=self.settings
        ) as repo:
            self.assertEqual(repo.list_documents(), [])


    def test_reject_populated_existing_destination(self):
        from PapersWithYou.documents.repository import DocumentRepository

        destination = self.root / 'populated_library'

        with DocumentRepository(destination) as repo:
            doc = Document.new(
                'example.pdf',
                'a' * 64,
                1024,
            )
            repo.add(doc)

        with self.assertRaises(ValueError):
            set_library_root(
                destination,
                settings_path=self.settings,
            )



if __name__ == '__main__':
    unittest.main()
