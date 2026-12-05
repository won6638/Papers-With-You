
"""2-E R1-R3: process crash and recovery tests.

No external network requests.
Each test uses an isolated TemporaryDirectory.
"""

import subprocess
import sys
import unittest

from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from pypdf import PdfWriter

from PapersWithYou.application import PapersWithYouApp
from PapersWithYou.documents.legacy_batch import (
    find_unfinished_imports,
)
from PapersWithYou.documents.repository import (
    DocumentRepository,
)
from PapersWithYou.model import Paper, Profile


# Executed in a SEPARATE Python process.
#
# os._exit() intentionally skips normal Python cleanup.
# Exit codes identify the exact simulated crash point.
CRASH_WORKER = r"""
import os
import sys

from pathlib import Path
from unittest.mock import patch

from PapersWithYou.application import PapersWithYouApp
from PapersWithYou.documents.repository import DocumentRepository


mode = sys.argv[1]
root = Path(sys.argv[2]).resolve()
run_id = sys.argv[3]

payload = (root / "fixture.pdf").read_bytes()

app = PapersWithYouApp(
    app_dir=root,
    output_dir=root / "downloads",
    library_root=root / "library",
)


class OfflineClient:

    def __init__(self, callback, contact):
        self.bytes_received = 0
        self.total_limit = None

    def fetch(self, url, destination, limit, stage):
        target = Path(destination)

        if mode == "r1":
            # Crash after writing an incomplete .part file.
            target.write_bytes(
                b"%PDF-1.7\nINCOMPLETE DOWNLOAD"
            )
            os._exit(71)

        if len(payload) > limit:
            raise RuntimeError("Fixture exceeds limit")

        target.write_bytes(payload)
        self.bytes_received += len(payload)

        return len(payload)


with patch(
    "PapersWithYou.application.Client",
    OfflineClient,
):
    if mode == "r1":
        app.download(run_id, [1])

    elif mode == "r2":

        def crash_before_database_insert(*args, **kwargs):
            # Called after staging directory was renamed
            # to its final document directory.
            os._exit(72)

        with patch.object(
            DocumentRepository,
            "add",
            side_effect=crash_before_database_insert,
        ):
            app.download(run_id, [1])

    elif mode == "r3":

        def crash_before_metadata_write(*args, **kwargs):
            # Called by collect() AFTER os.replace()
            # but BEFORE saving the legacy artifact record.
            os._exit(73)

        with patch(
            "PapersWithYou.service.atomic_json",
            side_effect=crash_before_metadata_write,
        ):
            app.download(run_id, [1])

    else:
        raise ValueError("Unknown crash mode")

raise RuntimeError(
    "The expected crash injection was not reached"
)
"""


def make_pdf():
    """Create a small, valid, local PDF."""

    writer = PdfWriter()
    writer.add_blank_page(
        width=200,
        height=200,
    )
    writer.add_metadata({
        "/Title": "Process Recovery Test",
    })

    output = BytesIO()
    writer.write(output)

    return output.getvalue()


class ProcessRecoveryTests(unittest.TestCase):

    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)

        self.root = Path(self.temp.name).resolve()
        self.downloads = self.root / "downloads"
        self.library = self.root / "library"

        self.payload = make_pdf()

        # Shared between parent and crash-worker processes.
        (self.root / "fixture.pdf").write_bytes(
            self.payload
        )

        self.app = PapersWithYouApp(
            app_dir=self.root,
            output_dir=self.downloads,
            library_root=self.library,
        )

        self.paper = Paper(
            provider="arxiv",
            paper_id="2601.00001",
            version="v1",
            title="Process Recovery Test",
            authors=["Test Author"],
            abstract="Crash recovery test",
            categories=["cs.AI"],
            published="2026-01-01",
            updated="2026-01-02",
            landing_url=(
                "https://arxiv.org/abs/2601.00001v1"
            ),
            pdf_url=(
                "https://arxiv.org/pdf/2601.00001v1"
            ),
        )

    def create_run(self):
        """Prepare a real SQLite run, without using arXiv."""

        with patch(
            "PapersWithYou.application.arxiv_search",
            return_value=([self.paper], 1),
        ):
            result = self.app.search(
                Profile(categories=["cs.AI"])
            )

        return result["run_id"]

    def crash_process(self, mode, run_id):
        """Start a child process that terminates abruptly."""

        result = subprocess.run(
            [
                sys.executable,
                "-c",
                CRASH_WORKER,
                mode,
                str(self.root),
                run_id,
            ],
            cwd=Path(__file__).resolve().parents[1],
            capture_output=True,
            text=True,
            timeout=20,
            check=False,
        )

        expected_codes = {
            "r1": 71,
            "r2": 72,
            "r3": 73,
        }

        self.assertEqual(
            result.returncode,
            expected_codes[mode],
            msg=(
                f"Unexpected child exit: {result.returncode}\n"
                f"stdout: {result.stdout}\n"
                f"stderr: {result.stderr}"
            ),
        )

    def resume_offline(self, run_id):
        """Resume using synthetic PDF bytes, never the internet."""

        calls = []
        payload = self.payload

        class OfflineClient:

            def __init__(self, callback, contact):
                self.bytes_received = 0
                self.total_limit = None

            def fetch(self, url, destination, limit, stage):
                calls.append(url)

                if len(payload) > limit:
                    raise RuntimeError(
                        "Fixture exceeds download limit"
                    )

                Path(destination).write_bytes(payload)
                self.bytes_received += len(payload)

                return len(payload)

        with patch(
            "PapersWithYou.application.Client",
            OfflineClient,
        ):
            result = self.app.resume(run_id)

        return result, calls

    def paper_directory(self):
        return (
            self.downloads
            / "papers"
            / self.paper.stem
        )

    # -------------------------------------------------
    # R1: Crash during PDF download
    # -------------------------------------------------

    def test_r1_crash_during_download_then_resume(self):
        run_id = self.create_run()

        self.crash_process("r1", run_id)

        job = self.app.get_run(run_id)["jobs"][0]

        self.assertEqual(
            job["status"],
            "downloading",
        )

        self.assertIsNone(job["pdf_path"])

        partial = (
            self.paper_directory() / "paper.pdf.part"
        )

        # The child exited without running finally.
        self.assertTrue(partial.is_file())

        # An incomplete download is never registered.
        self.assertEqual(
            self.app.list_documents(),
            [],
        )

        recovered, calls = self.resume_offline(run_id)

        self.assertEqual(
            recovered["status"],
            "complete",
        )

        # Download must restart.
        self.assertEqual(len(calls), 1)

        self.assertEqual(
            len(
                recovered["library_registration"]["imported"]
            ),
            1,
        )

        self.assertFalse(partial.exists())

        job = self.app.get_run(run_id)["jobs"][0]

        original = Path(job["pdf_path"])

        self.assertEqual(
            original.read_bytes(),
            self.payload,
        )

        self.assertEqual(
            len(self.app.list_documents()),
            1,
        )

    # -------------------------------------------------
    # R2: Crash after final folder creation,
    #     before the Document SQLite INSERT
    # -------------------------------------------------

    def test_r2_orphan_folder_blocks_registration(self):
        run_id = self.create_run()

        self.crash_process("r2", run_id)

        job = self.app.get_run(run_id)["jobs"][0]

        # The arXiv download finished before the crash.
        self.assertEqual(job["status"], "complete")

        original = Path(job["pdf_path"])
        self.assertEqual(
            original.read_bytes(),
            self.payload,
        )

        # The document folder exists, but SQLite
        # has no registered Document.
        with DocumentRepository(self.library) as repo:
            self.assertEqual(
                repo.list_documents(),
                [],
            )

            unfinished = find_unfinished_imports(repo)

        self.assertEqual(len(unfinished), 1)

        orphan = Path(unfinished[0])

        self.assertTrue(orphan.is_dir())
        self.assertTrue(
            (orphan / "original.pdf").is_file()
        )

        before = {
            p.name
            for p in (self.library / "documents").iterdir()
        }

        # Resume must NOT create another document
        # while an unregistered folder exists.
        recovered, calls = self.resume_offline(run_id)

        self.assertEqual(
            recovered["status"],
            "complete",
        )

        # The arXiv PDF is cached.
        self.assertEqual(calls, [])

        failures = (
            recovered["library_registration"]["failed"]
        )

        self.assertEqual(len(failures), 1)

        self.assertEqual(
            failures[0]["error_type"],
            "UnfinishedImportError",
        )

        self.assertEqual(
            recovered["library_registration"]["imported"],
            [],
        )

        after = {
            p.name
            for p in (self.library / "documents").iterdir()
        }

        # No additional folders and no deletion.
        self.assertEqual(after, before)

        self.assertTrue(orphan.exists())

        self.assertEqual(
            self.app.list_documents(),
            [],
        )

        self.assertEqual(
            original.read_bytes(),
            self.payload,
        )

    # -------------------------------------------------
    # R3: Crash after the downloaded PDF is moved
    #     into place but before DB metadata is saved
    # -------------------------------------------------

    def test_r3_recover_completed_pdf_without_fetch(self):
        run_id = self.create_run()

        self.crash_process("r3", run_id)

        job = self.app.get_run(run_id)["jobs"][0]

        self.assertEqual(
            job["status"],
            "downloading",
        )

        # There is no artifact entry in SQLite yet.
        self.assertIsNone(job["pdf_path"])

        paper_dir = self.paper_directory()

        pdfs = list(paper_dir.glob("*.pdf"))

        self.assertEqual(len(pdfs), 1)

        # A complete PDF survived the crash.
        self.assertEqual(
            pdfs[0].read_bytes(),
            self.payload,
        )

        self.assertFalse(
            (paper_dir / "metadata.json").exists()
        )

        recovered, calls = self.resume_offline(run_id)

        self.assertEqual(
            recovered["status"],
            "complete",
        )

        # No new network download is necessary.
        self.assertEqual(calls, [])

        self.assertEqual(
            len(
                recovered["library_registration"]["imported"]
            ),
            1,
        )

        job = self.app.get_run(run_id)["jobs"][0]

        self.assertEqual(
            job["status"],
            "recovered",
        )

        self.assertEqual(
            Path(job["pdf_path"]).read_bytes(),
            self.payload,
        )

        self.assertTrue(
            (paper_dir / "metadata.json").is_file()
        )

        self.assertEqual(
            len(self.app.list_documents()),
            1,
        )


if __name__ == "__main__":
    unittest.main()
