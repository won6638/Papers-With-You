"""2-E N1-N3: offline network fault and recovery integration tests."""

from contextlib import contextmanager
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from urllib.error import HTTPError
import unittest

from pypdf import PdfWriter

from PapersWithYou.application import PapersWithYouApp
from PapersWithYou.model import Paper, Profile
from PapersWithYou.net import Client, TransferError


def make_pdf(label):
    writer = PdfWriter()
    writer.add_blank_page(width=200, height=200)
    writer.add_metadata({"/Title": label})  # Distinct SHA-256 for each paper.
    output = BytesIO()
    writer.write(output)
    return output.getvalue()


class NoWaitGate:
    @contextmanager
    def enter(self):
        yield 0.0


class FakeResponse(BytesIO):
    status = 200

    def __init__(self, data, url):
        super().__init__(data)
        self.headers = {"Content-Length": str(len(data))}
        self.url = url

    def geturl(self):
        return self.url


class SequenceOpener:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = 0

    def open(self, request, timeout):
        self.calls += 1
        item = self.responses.pop(0)
        if isinstance(item, BaseException):
            raise item
        return item


class NetworkResilienceTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)

        self.root = Path(self.temp.name)
        self.downloads = self.root / "downloads"
        self.library = self.root / "library"
        self.app = PapersWithYouApp(
            app_dir=self.root,
            output_dir=self.downloads,
            library_root=self.library,
        )

        self.papers = []
        self.pdf_by_version = {}
        for number in (1, 2, 3):
            paper_id = f"2601.{number:05d}"
            paper = Paper(
                provider="arxiv",
                paper_id=paper_id,
                version="v1",
                title=f"Network Resilience Test {number}",
                authors=["Test Author"],
                abstract=f"Test paper {number}",
                categories=["cs.AI"],
                published="2026-01-01",
                updated="2026-01-02",
                landing_url=f"https://arxiv.org/abs/{paper_id}v1",
                pdf_url=f"https://arxiv.org/pdf/{paper_id}v1",
            )
            self.papers.append(paper)
            self.pdf_by_version[paper_id + "v1"] = make_pdf(paper.title)

    def search(self, count):
        with patch(
            "PapersWithYou.application.arxiv_search",
            return_value=(self.papers[:count], count),
        ):
            return self.app.search(
                Profile(categories=["cs.AI"], max_results=count)
            )["run_id"]

    def client_with_failures(self, failing_versions=()):
        data = self.pdf_by_version
        failing_versions = set(failing_versions)

        class FakeClient:
            def __init__(self, callback, contact):
                self.bytes_received = 0
                self.total_limit = None

            def fetch(self, url, path, limit, stage):
                version_id = url.rsplit("/", 1)[-1]
                payload = data[version_id]
                path = Path(path)
                if version_id in failing_versions:
                    # Simulate a broken connection after receiving some bytes.
                    path.write_bytes(payload[:32])
                    raise TransferError("network_error")
                if len(payload) > limit:
                    raise TransferError("size_limit")
                path.write_bytes(payload)
                self.bytes_received += len(payload)

        return FakeClient

    def test_n1_interrupted_download_then_resume(self):
        paper = self.papers[0]
        run_id = self.search(1)

        with patch(
            "PapersWithYou.application.Client",
            self.client_with_failures({paper.paper_id + paper.version}),
        ):
            first = self.app.download(run_id, [1])

        self.assertEqual(first["status"], "partial")
        self.assertEqual(len(first["library_registration"]["imported"]), 0)
        self.assertEqual(len(self.app.list_documents()), 0)
        self.assertEqual(self.app.get_run(run_id)["jobs"][0]["status"], "failed")
        partial = self.downloads / "papers" / paper.stem / "paper.pdf.part"
        self.assertFalse(partial.exists())

        with patch(
            "PapersWithYou.application.Client",
            self.client_with_failures(),
        ):
            resumed = self.app.resume(run_id)

        self.assertEqual(resumed["status"], "complete")
        self.assertEqual(len(resumed["library_registration"]["imported"]), 1)
        self.assertEqual(len(resumed["library_registration"]["failed"]), 0)
        self.assertEqual(len(self.app.list_documents()), 1)
        self.assertFalse(partial.exists())
        original = Path(self.app.get_run(run_id)["jobs"][0]["pdf_path"])
        self.assertEqual(original.read_bytes(), self.pdf_by_version[paper.paper_id + "v1"])

    def test_n2_http_429_503_retries_and_eventual_failure(self):
        url = self.papers[0].pdf_url
        payload = self.pdf_by_version[self.papers[0].paper_id + "v1"]

        for status in (429, 503):
            for recover in (True, False):
                with self.subTest(status=status, recover=recover):
                    events = []
                    waits = []
                    errors = [
                        HTTPError(
                            url,
                            status,
                            "Injected HTTP failure",
                            {"Retry-After": "3"} if status == 429 else {},
                            None,
                        )
                        for _ in range(2 if recover else 3)
                    ]
                    items = errors + ([FakeResponse(payload, url)] if recover else [])
                    opener = SequenceOpener(items)
                    client = Client(
                        lambda event, **values: events.append({"event": event, **values}),
                        gate=NoWaitGate(),
                        opener=opener,
                        sleep=waits.append,  # No real waiting.
                    )
                    target = self.root / f"n2-{status}-{recover}.part"

                    if recover:
                        self.assertEqual(
                            client.fetch(url, target, len(payload) + 100, "download"),
                            len(payload),
                        )
                        self.assertEqual(target.read_bytes(), payload)
                    else:
                        with self.assertRaises(TransferError) as raised:
                            client.fetch(url, target, len(payload) + 100, "download")
                        self.assertEqual(
                            raised.exception.reason,
                            "rate_limited" if status == 429 else "http_error",
                        )
                        self.assertFalse(target.exists())

                    self.assertEqual(opener.calls, 3)
                    self.assertEqual(len(waits), 2)
                    self.assertEqual(
                        len([e for e in events if e["event"] == "request"]),
                        3,
                    )
                    if status == 429:
                        self.assertGreaterEqual(waits[0], 3)

    def test_n3_middle_failure_keeps_others_and_recovers(self):
        run_id = self.search(3)
        failing = self.papers[1].paper_id + "v1"

        with patch(
            "PapersWithYou.application.Client",
            self.client_with_failures({failing}),
        ):
            first = self.app.download(run_id, [1, 2, 3])

        self.assertEqual(first["status"], "partial")
        self.assertEqual(len(first["library_registration"]["imported"]), 2)
        self.assertEqual(len(first["library_registration"]["failed"]), 0)
        jobs = self.app.get_run(run_id)["jobs"]
        self.assertEqual([job["status"] for job in jobs], ["complete", "failed", "complete"])
        self.assertIsNone(jobs[1]["pdf_path"])
        self.assertEqual(len(self.app.list_documents()), 2)

        # Preserve original A/C content across resume.
        preserved = {
            job["paper"]["paper_id"]: Path(job["pdf_path"]).read_bytes()
            for job in (jobs[0], jobs[2])
        }

        with patch(
            "PapersWithYou.application.Client",
            self.client_with_failures(),
        ):
            resumed = self.app.resume(run_id)

        self.assertEqual(resumed["status"], "complete")
        self.assertEqual(len(resumed["library_registration"]["imported"]), 1)
        self.assertEqual(len(resumed["library_registration"]["duplicate"]), 2)
        self.assertEqual(len(resumed["library_registration"]["failed"]), 0)

        jobs = self.app.get_run(run_id)["jobs"]
        self.assertEqual([job["status"] for job in jobs], ["cached", "complete", "cached"])
        documents = self.app.list_documents()
        self.assertEqual(len(documents), 3)
        self.assertEqual(len({doc["file"]["sha256"] for doc in documents}), 3)

        for job in jobs:
            version_id = job["paper"]["paper_id"] + job["paper"]["version"]
            self.assertEqual(Path(job["pdf_path"]).read_bytes(), self.pdf_by_version[version_id])
        for paper_id, original_bytes in preserved.items():
            match = next(job for job in jobs if job["paper"]["paper_id"] == paper_id)
            self.assertEqual(Path(match["pdf_path"]).read_bytes(), original_bytes)


if __name__ == "__main__":
    unittest.main()
