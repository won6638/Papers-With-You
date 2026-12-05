
"""Regression tests for historical arXiv metadata snapshots."""

import json
import unittest

from pathlib import Path
from tempfile import TemporaryDirectory

from scripts.real_arxiv_2e import check_metadata_snapshot


class MetadataSnapshotTests(unittest.TestCase):

    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)

        root = Path(self.temp.name)

        self.snapshot = root / "legacy_metadata.json"
        self.current = root / "metadata.json"

        self.sha = "a" * 64
        self.size = 12345

        self.metadata = {
            "provider": "arxiv",
            "paper_id": "1706.03762",
            "version": "v7",
            "title": "Attention Is All You Need",
            "authors": ["Test Author"],
            "file": {
                "sha256": self.sha,
                "bytes": self.size,
                "pages": 15,
            },
            "validated_at": "2026-11-29T10:00:00+00:00",
        }

        self.write(self.snapshot, self.metadata)
        self.write(self.current, self.metadata)

    @staticmethod
    def write(path, data):
        path.write_text(
            json.dumps(data, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

    def check(self):
        check_metadata_snapshot(
            self.snapshot,
            self.current,
            expected_sha256=self.sha,
            expected_bytes=self.size,
        )

    def test_new_validation_time_is_allowed(self):
        original_snapshot = self.snapshot.read_bytes()

        changed = dict(self.metadata)
        changed["validated_at"] = (
            "2026-11-30T03:00:00+00:00"
        )

        self.write(self.current, changed)

        self.check()

        # The historical snapshot remains unchanged.
        self.assertEqual(
            self.snapshot.read_bytes(),
            original_snapshot,
        )

    def test_changed_title_is_detected(self):
        changed = dict(self.metadata)
        changed["title"] = "Incorrect Title"

        self.write(self.current, changed)

        with self.assertRaisesRegex(
            AssertionError,
            "title",
        ):
            self.check()

    def test_changed_pdf_hash_or_size_is_detected(self):
        cases = (
            ("sha256", "b" * 64),
            ("bytes", self.size + 1),
        )

        for field, value in cases:
            with self.subTest(field=field):
                changed = dict(self.metadata)
                changed["file"] = dict(self.metadata["file"])
                changed["file"][field] = value

                self.write(self.current, changed)

                with self.assertRaisesRegex(
                    AssertionError,
                    "PDF hash/size mismatch",
                ):
                    self.check()

    def test_invalid_json_is_rejected(self):
        self.current.write_text(
            "{ invalid json",
            encoding="utf-8",
        )

        with self.assertRaises(AssertionError):
            self.check()


if __name__ == "__main__":
    unittest.main()
